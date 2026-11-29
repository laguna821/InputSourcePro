import contextlib
import io
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import input_source_pro_linux as app


class DeliveryTests(unittest.TestCase):
    def test_lost_reply_does_not_replay_toggle_or_invoke_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            address = Path(directory) / "control.sock"
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(str(address)); server.listen(1)
            received = []

            def serve():
                conn, _ = server.accept()
                received.append(conn.recv(8192))
                conn.close()  # effect could have happened; acknowledgement lost
                server.close()
            worker = threading.Thread(target=serve)
            worker.start()
            with patch.object(app, "SOCKET", address), patch.object(sys, "argv", ["isp", "toggle"]), \
                    patch.object(app.subprocess, "run") as run, contextlib.redirect_stderr(io.StringIO()):
                result = app.main()
            worker.join(2)
            self.assertEqual(result, 1)
            self.assertEqual(len(received), 1)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
