use async_channel::Sender;
use serde_json::Value;
use std::{
    io::{self, BufRead, BufReader, Write},
    path::Path,
    process::{Command, Stdio},
};

#[derive(Clone, Copy, PartialEq)]
pub enum State {
    Starting,
    Stage(&'static str),
    Ready,
    Failed(&'static str),
}

pub struct Session {
    pub send: Sender<Value>,
    pub replies: async_channel::Receiver<Value>,
}
pub fn start() -> (async_channel::Receiver<State>, Session) {
    let (send, requests) = async_channel::bounded(1);
    let (answers, replies) = async_channel::unbounded();
    let (tx, rx) = async_channel::unbounded();
    std::thread::spawn(move || {
        if let Err(error) = supervise(&tx, requests, answers) {
            eprintln!("SEVEN startup: {error}");
            let _ = tx.send_blocking(State::Failed("Check Python and your .venv setup."));
        }
    });
    (rx, Session { send, replies })
}

fn supervise(
    tx: &Sender<State>,
    requests: async_channel::Receiver<Value>,
    answers: Sender<Value>,
) -> io::Result<()> {
    let (mut child, lines) = launch("Runtime.desktop", requests)?;
    let mut ready = false;
    for line in lines {
        let line = line?;
        if !ready && line == "SEVEN_READY" {
            ready = true;
            if tx.send_blocking(State::Ready).is_err() {
                break;
            }
        } else if !ready && let Ok(event) = serde_json::from_str::<Value>(&line) {
            let label = match event["label"].as_str() {
                Some("Opening local storage") => "Opening local storage",
                Some("Loading language models") => "Loading language models",
                Some("Preparing memory") => "Preparing memory",
                Some("Starting session") => "Starting session",
                _ => continue,
            };
            if tx.send_blocking(State::Stage(label)).is_err() {
                break;
            }
        } else if ready && let Ok(text) = serde_json::from_str::<Value>(&line) {
            if answers.send_blocking(text).is_err() {
                break;
            }
        }
    }
    drop(answers);
    let status = child.wait()?;
    eprintln!("SEVEN runtime exited: {status}");
    let message = if ready {
        "The local session ended."
    } else {
        "Check the model, memory and session logs."
    };
    let _ = tx.send_blocking(State::Failed(message));
    Ok(())
}

/// A separate Python interpreter keeps speech model loading and audio I/O
/// independent of the chat command queue. Start it on the first voice action.
pub fn start_voice() -> Session {
    let (send, requests) = async_channel::unbounded();
    let (answers, replies) = async_channel::unbounded();
    std::thread::spawn(move || {
        let Ok((mut child, lines)) = launch("Voice", requests) else {
            return;
        };
        for line in lines.map_while(Result::ok) {
            if let Ok(event) = serde_json::from_str::<Value>(&line) {
                if answers.send_blocking(event).is_err() {
                    break;
                }
            }
        }
        drop(answers);
        let _ = child.wait();
    });
    Session { send, replies }
}

fn launch(
    module: &str,
    requests: async_channel::Receiver<Value>,
) -> io::Result<(
    std::process::Child,
    impl Iterator<Item = io::Result<String>> + use<>,
)> {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
    let python = if cfg!(windows) {
        ".venv/Scripts/python.exe"
    } else {
        ".venv/bin/python"
    };
    let mut cmd = Command::new(root.join(python));
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000); // CREATE_NO_WINDOW
    }
    let mut child = cmd
        .current_dir(root)
        .args(["-u", "-m", module])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()?;
    let mut input = child.stdin.take().unwrap();
    std::thread::spawn(move || {
        while let Ok(query) = requests.recv_blocking() {
            if writeln!(input, "{}", serde_json::to_string(&query).unwrap()).is_err() {
                break;
            }
        }
    });
    let lines = BufReader::new(child.stdout.take().unwrap()).lines();
    Ok((child, lines))
}
