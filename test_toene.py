import tempfile
import unittest
import wave
from unittest import mock

import toene


class ToeneTest(unittest.TestCase):
    def test_files_are_valid_and_short(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(toene, "written", set()):
            for kind in toene.TONES:
                with wave.open(toene.sound_file(kind, folder)) as fh:
                    self.assertTrue(.2 < fh.getnframes() / fh.getframerate() < 2)

    def test_problem_with_sound_never_raises(self):
        with mock.patch.object(toene, "sound_file", side_effect=OSError), \
                mock.patch.object(toene.winsound, "MessageBeep") as beep:
            toene.play("break", "x")
        beep.assert_called_once()


if __name__ == "__main__":
    unittest.main()
