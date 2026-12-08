"""HTTP smoke tests for pages and their styles when hosted at a URL prefix."""
import re
import threading
import unittest
from http.client import HTTPConnection
from urllib.parse import urljoin
from http.server import ThreadingHTTPServer

from app import Handler


class DeploymentAssetsTests(unittest.TestCase):
    def test_page_assets_at_root_and_behind_a_prefix(self):
        for prefix in ("", "/games"):
            with self.subTest(prefix=prefix):
                self.check_deployment(prefix)

    def check_deployment(self, prefix):
        class MountedHandler(Handler):
            def do_GET(self):
                if prefix and not self.path.startswith(prefix + "/"):
                    self.send_error(404)
                    return
                self.path = self.path[len(prefix):]
                super().do_GET()

            def log_message(self, *_args):
                pass

        def request(path):
            with_connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                with_connection.request("GET", path)
                response = with_connection.getresponse()
                return response.status, response.getheader("Content-Type"), response.getheader("Cache-Control"), response.read()
            finally:
                with_connection.close()

        with ThreadingHTTPServer(("127.0.0.1", 0), MountedHandler) as server:
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
            thread.start()
            try:
                for route in ("/", "/index.html", "/landing.html", "/?league=La+Liga", "/match-centre",
                              "/match-centre.html", "/past-games", "/match", "/match.html"):
                    with self.subTest(route=route):
                        url = prefix + route
                        status, _, _, body = request(url)
                        self.assertEqual(status, 200)
                        page = body.decode()
                        for target in re.findall(r'href="(\./(?:match-centre|match)\.html)"', page):
                            self.assertEqual(request(urljoin(url, target))[0], 200)
                        assets = [
                            ("scoreboard.css", "text/css", b"--charcoal"),
                            ("score-ui.js", "text/javascript", b"competitionLogos"),
                            ("ML-Monogram.svg", "image/svg+xml", b"<svg"),
                        ]
                        if "gameweeks-client.js" in page:
                            assets.append(("gameweeks-client.js", "text/javascript", b"gameweekData"))
                        for filename, mime, marker in assets:
                            pattern = r'(?:href|src)="([^"]*' + re.escape(filename) + r'(?:\?[^"]*)?)"'
                            asset = re.search(pattern, page)
                            self.assertIsNotNone(asset, filename)
                            status, content_type, cache, content = request(urljoin(url, asset[1]))
                            self.assertEqual(status, 200, (route, filename))
                            self.assertEqual(content_type.split(";")[0], mime)
                            self.assertEqual(cache, "no-cache")
                            self.assertIn(marker, content)
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main()
