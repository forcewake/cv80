"""Install the Finder image Quick Action for this checkout."""
import fcntl
import os
from pathlib import Path
import plistlib
import shlex
import sys
import tempfile
import uuid
from xml.parsers.expat import ExpatError


TITLE = "Preview on CV80"
BUNDLE_ID = "local.cv80.preview"
FINDER = "/System/Library/CoreServices/Finder.app"
INPUT = "com.apple.Automator.fileSystemObject.image"
OUTPUT = "com.apple.Automator.nothing"


def _workflow(command):
    parameters = {"COMMAND_STRING": command, "CheckedForUserDefaultShell": False,
                  "inputMethod": 1, "shell": "/bin/sh", "source": ""}
    action = {
        "ActionBundlePath": "/System/Library/Automator/Run Shell Script.action",
        "ActionName": "Run Shell Script", "BundleIdentifier": "com.apple.RunShellScript",
        "Class Name": "RunShellScriptAction", "AMActionVersion": "2.0.3",
        "CFBundleVersion": "2.0.3", "ActionParameters": parameters,
        "AMAccepts": {"Container": "List", "Optional": True, "Types": ["com.apple.cocoa.string"]},
        "AMProvides": {"Container": "List", "Types": ["com.apple.cocoa.string"]},
        "AMParameterProperties": {key: {} for key in parameters},
        "InputUUID": str(uuid.uuid4()), "OutputUUID": str(uuid.uuid4()), "UUID": str(uuid.uuid4()),
        "ShowWhenRun": False, "CanShowWhenRun": True,
    }
    metadata = {
        "workflowTypeIdentifier": "com.apple.Automator.servicesMenu",
        "serviceApplicationBundleID": "com.apple.finder", "serviceApplicationPath": FINDER,
        "serviceInputTypeIdentifier": INPUT, "serviceOutputTypeIdentifier": OUTPUT,
        "serviceProcessesInput": False, "applicationBundleID": "com.apple.finder",
        "applicationPath": FINDER, "inputTypeIdentifier": INPUT,
        "outputTypeIdentifier": OUTPUT, "processesInput": False, "useAutomaticInputType": False,
    }
    return {"AMApplicationBuild": "523", "AMApplicationVersion": "2.10",
            "AMDocumentVersion": "2", "actions": [{"action": action, "isViewVisible": True}],
            "connectors": {}, "workflowMetaData": metadata}


def install(cli, directory=None):
    """Create the workflow in Services, or stage it in the supplied directory."""
    cli = Path(cli).resolve(strict=True)
    directory = Path(directory) if directory is not None else Path.home() / "Library/Services"
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / (TITLE + ".workflow")
    # Keep the invoked Python path intact even when it is a virtualenv symlink.
    python = shlex.quote(os.path.abspath(sys.executable))
    command = f'exec {python} {shlex.quote(str(cli))} finder "$@"'
    info = {"CFBundleIdentifier": BUNDLE_ID, "CFBundleName": TITLE,
            "CFBundleShortVersionString": "1.0", "NSServices": [{
                "NSMenuItem": {"default": TITLE}, "NSMessage": "runWorkflowAsService",
                "NSRequiredContext": {"NSApplicationIdentifier": "com.apple.finder"},
                "NSSendFileTypes": ["public.image"],
            }]}
    with tempfile.TemporaryDirectory(prefix=".cv80-", dir=directory) as scratch:
        staged = Path(scratch) / target.name
        contents = staged / "Contents"
        contents.mkdir(parents=True)
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))
        (contents / "document.wflow").write_bytes(plistlib.dumps(_workflow(command)))
        fd = os.open(directory, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            if os.path.lexists(target):
                info_path = target / "Contents/Info.plist"
                try:
                    bundle_info = ({} if any(p.is_symlink() for p in (target, info_path.parent, info_path))
                                   else plistlib.loads(info_path.read_bytes()))
                    owned = isinstance(bundle_info, dict) and bundle_info.get("CFBundleIdentifier") == BUNDLE_ID
                except (OSError, ValueError, plistlib.InvalidFileException, ExpatError):
                    owned = False
                if not owned:
                    raise FileExistsError(f"A different Quick Action already exists at {target}")
                # Each update replaces a complete plist and preserves custom bundle resources.
                for name in ("document.wflow", "Info.plist"):
                    os.replace(contents / name, target / "Contents" / name)
            else:
                os.rename(staged, target)
        finally:
            os.close(fd)
    return target
