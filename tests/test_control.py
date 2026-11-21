import unittest

from csm import control


class StaticFileTest(unittest.TestCase):
    def test_serves_the_ui_and_nothing_else(self):
        for name in ("index.html", "classic.html", "app.css", "js/main.js"):
            self.assertIsNotNone(control.static_file(name), name)
        for name in ("", "nope.js", "js", "../csm/control.py", "../csm.config.json",
                     "js/../../README.md", "/etc/passwd"):
            self.assertIsNone(control.static_file(name), name)


if __name__ == "__main__":
    unittest.main()
