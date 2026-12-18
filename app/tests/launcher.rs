#![cfg(windows)]

use std::fs;
use std::path::Path;
use std::process::Command;

#[test]
fn pre_rename_terminal_command_survives_repeated_launches() {
    let profile = tempfile::tempdir().unwrap();
    let bin = profile.path().join(".local/bin");
    let repo = profile.path().join("Local Whisper flow");
    fs::create_dir_all(&bin).unwrap();
    fs::create_dir(&repo).unwrap();
    for name in ["flow.cmd", "openflow.cmd"] {
        let source = Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join(name);
        assert!(source.is_file(), "old installations need {name}");
        fs::copy(source, repo.join(name)).unwrap();
    }
    let shim = bin.join("flow.cmd");
    fs::write(&shim, format!("@call \"{}\\flow.cmd\" %*\r\n", repo.display())).unwrap();
    // No executable yet. Stand in for the expensive build and propagate its failure.
    fs::write(repo.join("build_exe.cmd"), "@if \"%~1\"==\"--start\" exit /b 17\r\n").unwrap();
    for command in [r".\flow.cmd", r".\flow.cmd", r".\openflow.cmd"] {
        let status = Command::new("cmd.exe")
            .args(["/d", "/c", command])
            .env("USERPROFILE", profile.path())
            .current_dir(&bin)
            .status()
            .unwrap();
        assert_eq!(status.code(), Some(17), "{command}");
        assert!(shim.is_file());
    }
}
