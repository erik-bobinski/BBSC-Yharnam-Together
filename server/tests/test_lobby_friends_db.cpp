// SPDX-FileCopyrightText: Copyright 2026 CLS_AMG (Amanises)
// SPDX-License-Identifier: GPL-2.0-or-later
// The lobby's friends in shadNet's database (lobby_friends_db.h): the search
// and the friend rules against a real database file, as the server runs them.
#include <iostream>

#include <QCoreApplication>
#include <QSqlQuery>
#include <QTemporaryDir>

#include "client_session.h"
#include "lobby_friends_db.h"

// The notifications go nowhere here (no connections): only the link needs it.
QByteArray ClientSession::BuildNotification(NotificationType,
                                            const QByteArray &payload) {
  return payload;
}

namespace {

bool Check(bool condition, const char *expression, int line) {
  if (!condition) {
    std::cerr << "check failed at line " << line << ": " << expression << '\n';
  }
  return condition;
}

#define CHECK(expression)                                                      \
  do {                                                                         \
    if (!Check((expression), #expression, __LINE__))                           \
      return 1;                                                                \
  } while (false)

using BloodborneWorld::DatabaseFriendBook;

std::string M(const char *npid) {
  return DatabaseFriendBook::MemberOf(QString::fromLatin1(npid));
}

int Run() {
  QTemporaryDir dir;
  CHECK(dir.isValid());
  Database db{"friends_test"};
  CHECK(db.Open(dir.filePath("shadnet.db")));
  for (const char *npid :
       {"CLS_AMG", "Kaniel", "Supermedo", "kanie_2", "100%_hunter"}) {
    const auto error = db.CreateAccount(
        QString::fromLatin1(npid), "secret-password", QStringLiteral(""),
        QString::fromLatin1(npid) + "@test.local");
    if (error) {
      std::cerr << npid << ": account error " << static_cast<int>(*error) << ' '
                << db.lastError().toStdString() << '\n';
    }
    CHECK(!error);
  }
  DatabaseFriendBook book{db, nullptr};

  CHECK(DatabaseFriendBook::NpidOf(M("CLS_AMG")) == "CLS_AMG");
  // The search: any case, names starting with the text first, LIKE's characters
  // as themselves.
  auto found = book.Search(M("CLS_AMG"), "KANIEL", 20);
  CHECK(found.size() == 1 && found[0].name == "Kaniel" &&
        found[0].member == M("Kaniel"));
  found = book.Search(M("CLS_AMG"), "medo", 20);
  CHECK(found.size() == 1 && found[0].name == "Supermedo");
  found = book.Search(M("CLS_AMG"), "an", 20);
  CHECK(found.size() == 2); // Kaniel, kanie_2 (none starts with it: by name)
  found = book.Search(M("CLS_AMG"), "e_", 20);
  CHECK(found.size() == 1 && found[0].name == "kanie_2");
  found = book.Search(M("CLS_AMG"), "100%", 20);
  CHECK(found.size() == 1 && found[0].name == "100%_hunter");
  CHECK(book.Search(M("CLS_AMG"), "a", 1).size() == 1);

  // A request, then the answer: friends both ways.
  CHECK(book.Add(M("CLS_AMG"), M("Nobody")) == "no such player");
  CHECK(book.Add(M("CLS_AMG"), M("CLS_AMG")) == "that is you");
  CHECK(book.Add(M("CLS_AMG"), M("Kaniel")).empty());
  CHECK(book.Add(M("CLS_AMG"), M("Kaniel")) == "request already sent");
  auto mine = book.Of(M("CLS_AMG"));
  auto theirs = book.Of(M("Kaniel"));
  CHECK(mine.sent.size() == 1 && mine.sent[0].name == "Kaniel" &&
        mine.friends.empty());
  CHECK(theirs.received.size() == 1 &&
        theirs.received[0].member == M("CLS_AMG"));
  CHECK(book.Add(M("Kaniel"), M("CLS_AMG")).empty());
  CHECK(book.Of(M("CLS_AMG")).friends.size() == 1 &&
        book.Of(M("Kaniel")).friends.size() == 1);
  CHECK(book.Add(M("CLS_AMG"), M("Kaniel")) == "already friends");
  // The game's own lists read the same table (cmd_friend.cpp's rows).
  const auto me = db.GetUserId("CLS_AMG");
  CHECK(me && db.GetRelationships(*me).friends.size() == 1);

  // Declined: gone for both; taken back: gone too.
  CHECK(book.Add(M("Supermedo"), M("CLS_AMG")).empty());
  CHECK(book.Decline(M("CLS_AMG"), M("Supermedo")).empty());
  CHECK(book.Of(M("Supermedo")).sent.empty() &&
        book.Of(M("CLS_AMG")).received.empty());
  CHECK(book.Decline(M("CLS_AMG"), M("Supermedo")) ==
        "no request from this player");
  CHECK(book.Add(M("CLS_AMG"), M("Supermedo")).empty());
  CHECK(book.Remove(M("CLS_AMG"), M("Supermedo")).empty());
  CHECK(book.Of(M("Supermedo")).received.empty());

  // Removed: no longer friends on either side.
  CHECK(book.Remove(M("Kaniel"), M("CLS_AMG")).empty());
  CHECK(book.Of(M("CLS_AMG")).friends.empty() &&
        book.Of(M("Kaniel")).friends.empty());
  CHECK(book.Remove(M("Kaniel"), M("CLS_AMG")) == "not a friend");

  // A block (the game's AddBlock) refuses a request either way.
  const auto super = db.GetUserId("Supermedo");
  CHECK(super &&
        db.SetRelStatus(*super, *me,
                        static_cast<uint8_t>(FriendStatus::Blocked), 0));
  CHECK(book.Add(M("CLS_AMG"), M("Supermedo")) ==
        "this player cannot be added");

  // Without accounts (a server at home) the account's name is an id the
  // launcher made: a friend is its hunter's name, also in a server started
  // again (the database opened anew), and "Hunter" while nobody heard one.
  for (const char *id : {"p3f9a0c51d27e84", "p8b1e6d40a97c25", "pc02d7f915ab63e"}) {
    CHECK(!db.CreateAccount(QString::fromLatin1(id), "secret-password",
                            QStringLiteral(""),
                            QString::fromLatin1(id) + "@test.local"));
  }
  const std::string ada = M("p3f9a0c51d27e84"), ivan = M("p8b1e6d40a97c25"),
                    unseen = M("pc02d7f915ab63e");
  CHECK(book.Add(ada, ivan).empty() && book.Add(ivan, ada).empty());
  CHECK(book.Add(ada, unseen).empty() && book.Add(M("Kaniel"), ada).empty());
  CHECK(book.Of(ada).friends[0].name == "Hunter");
  CHECK(book.Of(ada).friends[0].member == ivan);
  book.NoteName(ada, "Ada");
  book.NoteName(ivan, "Old name");
  book.NoteName(ivan, "Иван Грозный"); // the last one it played
  book.NoteName(M("nobody"), "Nobody");
  {
    Database again{"friends_test_again"};
    CHECK(again.Open(dir.filePath("shadnet.db")));
    DatabaseFriendBook later{again, nullptr};
    const auto lists = later.Of(ada);
    CHECK(lists.friends.size() == 1 && lists.friends[0].name == "Иван Грозный");
    CHECK(lists.sent.size() == 1 && lists.sent[0].name == "Hunter");
    // An account its player named keeps that name until a hunter is known.
    CHECK(lists.received.size() == 1 && lists.received[0].name == "Kaniel");
    // Found by the hunter's name in any case, never by a made-up id.
    found = later.Search(ada, "иван", 20);
    CHECK(found.size() == 1 && found[0] == lists.friends[0]);
    found = later.Search(ada, "ГРОЗ", 20);
    CHECK(found.size() == 1 && found[0].member == ivan);
    CHECK(later.Search(ada, "p8b1", 20).empty());
    CHECK(later.Search(ada, "%", 20).size() == 1); // 100%_hunter
    found = later.Search(ada, "kan", 20);
    CHECK(found.size() == 2);
  }
  // A player gone from the server takes the name with it.
  const auto ivans = db.GetUserId("p8b1e6d40a97c25");
  CHECK(ivans && db.HunterNames({*ivans}).size() == 1);
  CHECK(db.DeleteUser(*ivans) && db.HunterNames({*ivans}).isEmpty());

  // A database from before the names (no such table): nothing is lost.
  {
    QSqlQuery drop{db.Conn()};
    CHECK(drop.exec("DROP TABLE hunter_name"));
    Database old{"friends_test_old"};
    CHECK(old.Open(dir.filePath("shadnet.db")));
    DatabaseFriendBook later{old, nullptr};
    CHECK(later.Of(ada).sent.size() == 1 && later.Of(ada).received.size() == 1);
    CHECK(later.Of(ada).sent[0].name == "Hunter");
    later.NoteName(unseen, "Eileen");
    CHECK(later.Of(ada).sent[0].name == "Eileen");
  }
  std::cout << "lobby friends db: all checks passed\n";
  return 0;
}

} // namespace

int main(int argc, char **argv) {
  QCoreApplication app{argc, argv};
  return Run();
}
