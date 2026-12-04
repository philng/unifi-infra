"""bin/tf-env must hand every argument to the command unchanged, even though
`bws run` joins its arguments and runs them with `sh -c` (stubbed here)."""
import os
import shutil
import subprocess
import tempfile
import unittest

BIN = os.path.join(os.path.dirname(__file__), "..", "bin")


class TfEnvQuoting(unittest.TestCase):
    def test_args_survive(self):
        with tempfile.TemporaryDirectory() as d:
            b = os.path.join(d, "bin")
            os.mkdir(b)
            shutil.copy(os.path.join(BIN, "tf-env"), b)
            for name, body in {
                "bws-creds": 'export BWS_PROJECT_ID=p\nexec "$@"\n',
                "backup-path-env": 'exec "$@"\n',
                # Like the real `bws run`: drop options, join the command with spaces, run it with sh -c.
                "bws": 'shift 3; [ "$1" = -- ] && shift; exec sh -c "$*"\n',
            }.items():
                with open(os.path.join(b, name), "w") as f:
                    f.write("#!/bin/sh\n" + body)
                os.chmod(os.path.join(b, name), 0o755)
            args = ["clean baseline", "it's", 'a "b"', "$HOME", "x;y", ""]
            env = dict(os.environ, PATH=b + os.pathsep + os.environ["PATH"])
            out = subprocess.run([os.path.join(b, "tf-env"), "python3", "-c",
                                  "import json,sys; print(json.dumps(sys.argv[1:]))", *args],
                                 capture_output=True, text=True, env=env, check=True).stdout
            import json
            self.assertEqual(json.loads(out), args)


if __name__ == "__main__":
    unittest.main()
