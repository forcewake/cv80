import json
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unittest

from cv80_finder import BUNDLE_ID, install


ROOT = Path(__file__).resolve().parent


class FinderWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        # Punctuation in both the checkout and images must remain ordinary argv characters.
        folder = self.root / "checkout $(not-a-command)'s"
        folder.mkdir()
        self.cli = folder / "cv80"
        self.log = folder / "invoked.json"
        self.cli.write_text(
            "import json,sys\nfrom pathlib import Path\n"
            "Path(__file__).with_name('invoked.json').write_text(json.dumps([sys.executable,*sys.argv[1:]]))\n"
        )
        self.services = self.root / "Staged Services"

    def test_install_accepts_finder_images_and_passes_argv_without_shell_expansion(self):
        action = install(self.cli, self.services)
        info = plistlib.loads((action / "Contents/Info.plist").read_bytes())
        self.assertEqual(info["CFBundleIdentifier"], BUNDLE_ID)
        service, = info["NSServices"]
        self.assertEqual(service["NSSendFileTypes"], ["public.image"])
        self.assertEqual(service["NSMessage"], "runWorkflowAsService")
        self.assertEqual(service["NSRequiredContext"]["NSApplicationIdentifier"], "com.apple.finder")
        doc = plistlib.loads((action / "Contents/document.wflow").read_bytes())
        self.assertEqual(doc["workflowMetaData"]["workflowTypeIdentifier"], "com.apple.Automator.servicesMenu")
        step, = doc["actions"]
        params = step["action"]["ActionParameters"]
        self.assertEqual(params["inputMethod"], 1)
        inputs = [str(self.root / "first & foremost.png"), str(self.root / "second '$HOME'.jpg")]
        subprocess.run([params["shell"], "-c", params["COMMAND_STRING"], "action", *inputs], check=True)
        self.assertEqual(json.loads(self.log.read_text()), [sys.executable, "finder", *inputs])
        # Installing again also refreshes the recorded checkout when the user moves it.
        moved = self.root / "new checkout"
        self.cli.rename(moved)
        self.assertEqual(install(moved, self.services), action)
        doc = plistlib.loads((action / "Contents/document.wflow").read_bytes())
        command = doc["actions"][0]["action"]["ActionParameters"]["COMMAND_STRING"]
        subprocess.run(["/bin/sh", "-c", command], check=True)
        self.assertEqual(json.loads((self.root / "invoked.json").read_text()), [sys.executable, "finder"])

    def test_install_preserves_an_existing_foreign_workflow(self):
        action = self.services / "Preview on CV80.workflow" / "Contents"
        action.mkdir(parents=True)
        info = action / "Info.plist"
        info.write_bytes(plistlib.dumps({"CFBundleIdentifier": "example.other"}))
        with self.assertRaises(FileExistsError):
            install(self.cli, self.services)
        self.assertEqual(plistlib.loads(info.read_bytes())["CFBundleIdentifier"], "example.other")

    @unittest.skipUnless(sys.platform == "darwin", "Apple Automator runtime")
    def test_automator_runs_the_staged_workflow_with_only_a_local_recording_cli(self):
        action = install(self.cli, self.services)
        image = self.root / "photo & one.png"
        image.touch()
        subprocess.run(["/usr/bin/automator", "-i", str(image), str(action)], check=True,
                       capture_output=True, timeout=30)
        self.assertEqual(json.loads(self.log.read_text()), [sys.executable, "finder", str(image)])


@unittest.skipUnless(sys.platform == "darwin", "AppKit SDK")
class FinderPreviewTests(unittest.TestCase):
    def test_recipe_preview_paths_and_out_of_order_selection_completion(self):
        # This entry point runs the same Swift state and process code without starting NSApplication.
        checks = r'''
let temp = URL(fileURLWithPath: CommandLine.arguments[1])
let input = temp.appendingPathComponent("A $B.jpg")
let second = temp.appendingPathComponent("B 'A'.jpg")
let old = PreviewFiles(jpeg: temp.appendingPathComponent("old.jpg"))
let visible = PreviewFiles(jpeg: temp.appendingPathComponent("new.jpg"))
let single = Selection(images: [input], preset: "photo", profile: nil, fit: nil, x: 0.5, y: 0.5)
precondition(single.arguments(for: old) == ["prepare", input.path, old.jpeg.path, "--recipe", old.recipe.path, "--preset", "photo"])
let diptych = Selection(images: [input, second], preset: "bw", profile: "none", fit: "fill", x: 0.25, y: 1)
precondition(diptych.arguments(for: visible) == ["sheet", "diptych", visible.jpeg.path, input.path, second.path,
             "--recipe", visible.recipe.path, "--preset", "bw", "--profile=none", "--fit", "fill", "--focus", "0.25,1.0"])
let all = Selection(images: [input], preset: "photo", profile: "-Pack 2", fit: "contain", x: 0, y: 1)
precondition(all.arguments(for: old)!.suffix(3) == ["--profile=-Pack 2", "--fit", "contain"])
var state = PreviewState()
state.invalidate()
let superseded = state.generation
state.invalidate()
precondition(!state.accept(old, generation: superseded))
precondition(state.beginPrint(allowCopy: false) == nil)
precondition(state.accept(visible, generation: state.generation))
let files = state.beginPrint(allowCopy: false)!
precondition(files == visible)
precondition(files.printArguments == ["print", "--prepared", visible.jpeg.path, "--recipe", visible.recipe.path])
precondition(state.beginPrint(allowCopy: true) == nil)
state.finishPrint()
precondition(state.beginPrint(allowCopy: false) == nil)
precondition(state.beginPrint(allowCopy: true) == visible)
state.finishPrint()
state.invalidate()
precondition(!state.sent && state.visible == nil)
let runner = CLI(path: temp.appendingPathComponent("record.py"),
                 python: URL(fileURLWithPath: CommandLine.arguments[2]), scratch: temp)
let result = runner.run(diptych.arguments(for: visible)!)
precondition(result.ok && result.diagnostics == "diagnostic from fake CLI")
precondition((try! JSONSerialization.jsonObject(with: Data(result.output.utf8)) as! [String]) == diptych.arguments(for: visible))
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "record.py").write_text("import json,sys\nprint(json.dumps(sys.argv[1:]))\n"
                                            "print('diagnostic from fake CLI',file=sys.stderr)\n")
            source = root / "checks.swift"
            source.write_text((ROOT / "platform/finder/preview.swift").read_text() + "\n" + checks)
            binary = root / "checks"
            subprocess.run(["xcrun", "swiftc", "-D", "CV80_FINDER_TEST", str(source), "-o", str(binary)],
                           check=True, timeout=90)
            subprocess.run([str(binary), str(root), sys.executable], check=True, timeout=30)


if __name__ == "__main__":
    unittest.main()
