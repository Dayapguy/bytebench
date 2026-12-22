"""Turn a film into an MP4 that any player opens.

    python3 -m bytebench film demo.hex --out out --raw out/video.rgb
    python experiments/film_video.py out demo.mp4

Needs ffmpeg on PATH, or the imageio-ffmpeg package.
"""

import os
import shutil
import subprocess
import sys


def ffmpeg():
    found = shutil.which("ffmpeg")
    if found:
        return found
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def main(argv):
    out, target = argv
    subprocess.run(
        [ffmpeg(), "-y", "-loglevel", "error",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "320x180", "-r", "24",
         "-i", os.path.join(out, "video.rgb"), "-i", os.path.join(out, "audio.wav"),
         # four screen pixels for each of the film's, without smoothing
         "-vf", "scale=1280:720:flags=neighbor", "-c:v", "libx264", "-crf", "18",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
         target], check=True)


if __name__ == "__main__":
    main(sys.argv[1:])
