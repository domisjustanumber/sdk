"""One measured program: `python worker.py <opencv | sdk> <read | reopen> <passes> <frames> <path>...`. It prints JSON.

A path is a video file or the folder of a take with one camera. `read` reads each path in its own thread.
`reopen` opens the first path 1,000 times and reads one frame each time. A wrong number of frames is an error.
"""

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psutil


def opencv(path: Path) -> int:
    import cv2

    if path.is_dir():
        (path,) = path.glob("synchronized_videos/*.mkv")
    capture, count = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG), 0
    while capture.read()[0]:
        count += 1
    capture.release()
    return count


def sdk(path: Path, stop: int | None = None) -> int:
    from freemocap_sdk.media import VideoFile, open_take

    with open_take(path) if path.is_dir() else VideoFile(path) as opened:
        file = opened.cameras[0] if path.is_dir() else opened
        return sum(frame.bgr().size > 0 for frame in file.frames(0, stop))


def main(library: str, task: str, passes: int, frames: int, *paths: str) -> dict:
    process, memory, threads = psutil.Process(), [], []
    files = [Path(path) for path in paths]
    if task == "reopen":
        for _ in range(1000):
            assert sdk(files[0], stop=1) == 1
            memory.append(process.memory_info().rss)
            threads.append(process.num_threads())
        return {"memory": memory, "threads": threads}

    def read(path: Path) -> None:
        for _ in range(passes):
            count = (opencv if library == "opencv" else sdk)(path)
            assert count == frames, f"{count} frames of {frames}"

    before, start = process.num_threads(), time.perf_counter()
    with ThreadPoolExecutor(len(files)) as pool:
        readers = [pool.submit(read, path) for path in files]
        turn = 0
        while not all(reader.done() for reader in readers):
            memory.append(process.memory_info().rss)
            if turn % 10 == 0:  # a slow call
                threads.append(process.num_threads() - before - len(files))
            turn += 1
            time.sleep(0.02)
        seconds = time.perf_counter() - start
    for reader in readers:
        reader.result()  # raises the error of the reader
    return {"seconds": seconds, "peak": max(memory), "threads": max(threads)}


if __name__ == "__main__":
    _, library, task, passes, frames, *paths = sys.argv
    __import__("cv2" if library == "opencv" else "freemocap_sdk.media")  # before the clock starts
    print(json.dumps(main(library, task, int(passes), int(frames), *paths)))
