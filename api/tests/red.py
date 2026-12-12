"""Pictures and videos where a red square is the face."""

import subprocess

import cv2
import numpy as np
from offbeat_api.faces import Face


class RedFinder:
    """Takes the red square in a picture as the only face."""

    def faces(self, image, recognize=None):
        red = (image[:, :, 2] > 150) & (image[:, :, 0] < 100) & (image[:, :, 1] < 100)
        ys, xs = np.nonzero(red)
        if len(xs) < 50:
            return []
        h, w = image.shape[:2]
        return [Face(xs.mean() / w, ys.mean() / h, np.ptp(xs) / w, np.ptp(ys) / h)]


def picture(x, w=640, h=360, grey=90):
    image = np.full((h, w, 3), grey, np.uint8)
    if x is not None:
        image[140:200, x : x + 60] = (0, 0, 255)
    return image


def write(path, image):
    cv2.imencode(path.suffix, image)[1].tofile(path)
    return path


def video(path, xs, *sound):
    """30 fps video with the square at each of `xs`, or (x, grey of the background);
    `sound`: ffmpeg arguments for a second input."""
    frames = [picture(x[0], grey=x[1]) if isinstance(x, tuple) else picture(x) for x in xs]
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "640x360"]
    cmd += ["-r", "30", "-i", "-", *sound, "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(cmd, input=b"".join(f.tobytes() for f in frames), check=True)
    return path
