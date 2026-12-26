import unittest

import numpy as np

from crop_arena import crop


class ArenaTests(unittest.TestCase):
    def setUp(self):
        self.grid = np.full((40, 40), 254, dtype=np.uint8)
        self.grid[5, 12] = 0
        self.grid[20, 30] = 205

    def test_orientation(self):
        for turns in range(4):
            out = crop(self.grid, [-1, -1, 0], .05, [0, 0], 90 * turns)
            np.testing.assert_array_equal(out, np.rot90(self.grid, -turns))

    def test_outside_is_unknown(self):
        out = crop(self.grid, [-1, -1, 0], .05, [.5, 0], 0)
        self.assertTrue((out[:, 30:] == 205).all())
        np.testing.assert_array_equal(out[:, :30], self.grid[:, 10:])

    def test_small_obstacle(self):
        grid = np.full((100, 100), 254, dtype=np.uint8)
        grid[50, 50] = 0
        out = crop(grid, [-1.5, -1.5, 0], .03, [0, 0], 85)
        self.assertTrue((out[19:21, 19:21] == 0).any())


if __name__ == '__main__':
    unittest.main()
