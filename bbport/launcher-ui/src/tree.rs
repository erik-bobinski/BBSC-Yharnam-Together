//! What the launcher describes (bbport_window.py): widgets with properties, a place in their parent and an
//! order. A message replaces the widgets it names whole.

use gpui::SharedString;
use serde::Deserialize;
use std::collections::HashMap;

pub type Id = u64;

fn text<'de, D: serde::Deserializer<'de>>(source: D) -> Result<SharedString, D::Error> {
    String::deserialize(source).map(SharedString::from)
}

fn texts<'de, D: serde::Deserializer<'de>>(source: D) -> Result<Vec<SharedString>, D::Error> {
    Vec::<String>::deserialize(source).map(|items| items.into_iter().map(SharedString::from).collect())
}

/// The value of a control: a text field's text, a slider's or a progress bar's number.
#[derive(Clone, Debug, Default, Deserialize, PartialEq)]
#[serde(untagged)]
pub enum Value {
    Number(f32),
    Text(String),
    #[default]
    None,
}

impl Value {
    pub fn number(&self) -> f32 {
        if let Value::Number(number) = self { *number } else { 0. }
    }

    pub fn text(&self) -> &str {
        if let Value::Text(text) = self { text } else { "" }
    }
}

/// Every property any widget has; each kind reads its own (the names are those of bbport_window.py).
#[derive(Clone, Debug, Default, Deserialize)]
#[serde(default)]
pub struct Props {
    #[serde(deserialize_with = "text")]
    pub t: SharedString,
    #[serde(deserialize_with = "text")]
    pub info: SharedString,
    #[serde(deserialize_with = "text")]
    pub tip: SharedString,
    #[serde(deserialize_with = "text")]
    pub hint: SharedString,
    #[serde(deserialize_with = "texts")]
    pub items: Vec<SharedString>,
    pub st: String,
    pub fg: String,
    pub look: String,
    pub icon: String,
    pub line: String,
    pub secret: String,
    pub state: String,
    pub wrap: f32,
    pub w: f32,
    pub h: f32,
    pub one: bool,
    pub off: bool,
    pub on: bool,
    pub pick: bool,
    pub busy: bool,
    pub click: bool,
    pub clear: bool,
    pub at: i64,
    pub rows: u32,
    /// How many characters at a label's start are bold.
    pub lead: usize,
    pub grey: Vec<usize>,
    pub v: Value,
    pub n: u64,
    pub lo: f32,
    pub hi: f32,
    /// A grid's columns: (least width, share of the rest).
    pub cols: Vec<(f32, f32)>,
}

/// Where a widget is in its parent: tkinter's three ways.
#[derive(Clone, Debug, Deserialize)]
#[serde(tag = "m", rename_all = "lowercase")]
pub enum Place {
    Pack {
        s: char,
        f: String,
        e: bool,
        a: String,
        x: (f32, f32),
        y: (f32, f32),
    },
    Grid {
        r: u32,
        c: usize,
        n: usize,
        st: String,
        x: (f32, f32),
        y: (f32, f32),
    },
    Place(Spot),
}

#[derive(Clone, Debug, Default, Deserialize)]
#[serde(default)]
pub struct Spot {
    pub x: f32,
    pub y: f32,
    pub relx: f32,
    pub rely: f32,
    pub relwidth: f32,
    pub anchor: String,
    pub width: f32,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Node {
    pub id: Id,
    #[serde(rename = "k")]
    pub kind: String,
    #[serde(rename = "p")]
    pub props: Props,
    #[serde(rename = "g", default)]
    pub place: Option<Place>,
    #[serde(rename = "c")]
    pub kids: Vec<Id>,
    /// Text for the end of a log.
    #[serde(default)]
    pub add: String,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(tag = "do", rename_all = "lowercase")]
pub enum Order {
    Title { text: String },
    Animate { on: bool },
    Focus { id: Id },
    Copy { text: String },
    Capture { on: bool },
    Message { id: u64, look: String, title: String, text: String, buttons: Vec<String> },
    Folder { id: u64, title: String },
    Files { id: u64, title: String },
    Quit,
    /// For pictures and tests: a picture of the window; the pointer over a widget; a click on it, or the wheel;
    /// keys pressed.
    Shot { path: String },
    Hover { id: Id },
    Click { id: Id },
    Wheel { id: Id, lines: f32 },
    Keys { keys: String },
    /// FRAMES pictures one after another, as raw RGBA in one file.
    Film { path: String, frames: u32 },
}

#[derive(Debug, Deserialize)]
pub struct Message {
    #[serde(rename = "w")]
    pub widgets: Vec<Node>,
    #[serde(rename = "x")]
    pub gone: Vec<Id>,
    #[serde(rename = "cmd")]
    pub orders: Vec<Order>,
}

pub type Nodes = HashMap<Id, Node>;
