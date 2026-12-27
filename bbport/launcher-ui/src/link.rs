//! The pipe to the launcher's logic (bbport_window.py), one JSON object per line. Normally this window is
//! what the player starts, and it starts the logic; with `--attach` the logic started this window instead.

use anyhow::{Context as _, Result};
use futures::channel::mpsc::{UnboundedReceiver, unbounded};
use serde_json::Value;
use std::{
    io::{BufRead, BufReader, Read, Write},
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::{Arc, Mutex},
};

use crate::{system, tree::Message};

#[derive(Clone)]
pub struct Link {
    target: Arc<Mutex<Box<dyn Write + Send>>>,
}

impl Link {
    /// Sends one event; when the logic is gone the end of its pipe says so, not this.
    pub fn send(&self, event: Value) {
        let mut line = event.to_string();
        line.push('\n');
        if let Ok(mut target) = self.target.lock() {
            let _ = target.write_all(line.as_bytes()).and_then(|_| target.flush());
        }
    }
}

/// The program that has the logic, and what it is started with: the release's, or, for a source tree,
/// Python (BB_PYTHON) with the launcher's script (BB_CORE).
pub fn core_command() -> Command {
    let mut command = match std::env::var_os("BB_CORE") {
        Some(script) => {
            let mut command = Command::new(std::env::var_os("BB_PYTHON").unwrap_or_else(|| "python".into()));
            command.arg(script);
            command
        }
        None => {
            let here = std::env::current_exe().ok().and_then(|exe| exe.parent().map(PathBuf::from));
            Command::new(system::core(&here.unwrap_or_default()))
        }
    };
    system::hide_console(&mut command);
    command
}

/// Links to the logic. The receiver ends when the logic does.
pub fn connect(attach: bool) -> Result<(Link, UnboundedReceiver<Message>, Option<Child>)> {
    let (source, target, child): (Box<dyn Read + Send>, Box<dyn Write + Send>, _) = if attach {
        (Box::new(std::io::stdin()), Box::new(std::io::stdout()), None)
    } else {
        let mut command = core_command();
        command.env("BB_WINDOW_PIPE", "1").stdin(Stdio::piped()).stdout(Stdio::piped());
        let mut child = command.spawn().with_context(|| format!("could not start {:?}", command.get_program()))?;
        let pipes = child.stdout.take().zip(child.stdin.take()).context("no pipe to the launcher's logic")?;
        (Box::new(pipes.0), Box::new(pipes.1), Some(child))
    };
    let (sender, receiver) = unbounded();
    std::thread::spawn(move || {
        for line in BufReader::new(source).lines() {
            let Ok(line) = line else { break };
            match serde_json::from_str::<Message>(&line) {
                Ok(message) => {
                    if sender.unbounded_send(message).is_err() {
                        break;
                    }
                }
                Err(error) => eprintln!("a message this window does not understand: {error}\n{line:.400}"),
            }
        }
    });
    Ok((Link { target: Arc::new(Mutex::new(target)) }, receiver, child))
}
