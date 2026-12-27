use async_channel::Sender;
use std::{
    io::{self, BufRead, BufReader},
    path::Path,
    process::{Command, Stdio},
};

#[derive(Clone, Copy, PartialEq)]
pub enum State {
    Starting,
    Ready,
    Failed(&'static str),
}

pub fn start() -> async_channel::Receiver<State> {
    let (tx, rx) = async_channel::unbounded();
    std::thread::spawn(move || {
        if let Err(error) = supervise(&tx) {
            eprintln!("SEVEN startup: {error}");
            let _ = tx.send_blocking(State::Failed("Check Python and your .venv setup."));
        }
    });
    rx
}

fn supervise(tx: &Sender<State>) -> io::Result<()> {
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
        .args(["-u", "-m", "Runtime.desktop"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()?;
    // Child::wait closes stdin. Retain our write end for the lifetime of the UI.
    let _session = child.stdin.take();
    let mut ready = false;
    for line in BufReader::new(child.stdout.take().unwrap()).lines() {
        if line?.trim() == "SEVEN_READY" && !ready {
            ready = true;
            if tx.send_blocking(State::Ready).is_err() {
                return Ok(());
            }
        }
    }
    drop(_session);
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
