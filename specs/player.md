# The player and the video decoder of the SDK

Status: **approved by the owner on 2026-12-25.** The change of the server and the decoder to Rust [D 2026-12-26] (1, 3, 4.1, 4.8, 11 to 14) was approved on 2026-12-26. This document is normative.
The failing tests come first, then the code.

## 1. What this spec gives

One player and one video decoder, both in the SDK. SkellyCam, FreeMoCap and SkellySync use them for
each video file that they open: to show it and to process it.

| Part | Folder | Name | Needs |
|---|---|---|---|
| The decoder | `packages/media` | `freemocap-sdk-media`, import `freemocap_sdk.media` | NumPy. Rust and FFmpeg are inside |
| The player server | `packages/media` | the same package, import `freemocap_sdk.player` | nothing more |
| The player | `packages/player` | `@freemocap/player` | no React, no dependency |
| The ready component | `packages/player` | `@freemocap/player/react` | React as a peer dependency |

### 1.1 Marks

- **[D]**: decided by the owner. The number is that of the grilling (P1 to P35, Q1669 to Q1708) when it has one.
- **[A n]**: a choice of the agent. Section 14 lists each one.
- **[M]**: measured. The source is `research/h264_study/part_d/` of skellycam, branch `dom/research`,
  commit a6c4969ad, unless the text names another one. The machine: i7-14700K, RTX 3070, Windows 11, synthetic video.
- **[NV]**: not verified.
- **SFF-nnn**: a requirement of the recording format, `recording-files/SPEC.md` of skellyspecs, commit d9e3d29.
- **OLD n**: section n of `specs/player.md` of skellycam, commit 0b1b341c8: the player of today.

### 1.2 Terms

| Term | Meaning |
|---|---|
| own recording | A take folder of the skellyspecs format. Its camera files have one of three forms: JPEG, all-intra H.264, 15-frame H.264 |
| other video | Each other video file: a FreeMoCap v1 recording, a phone video, a file of another program |
| re-wrap | To put the stored frames into another container. No decode, no encode, no change of a picture |
| convert | To decode a file and encode it again as H.264 |
| segment | One fragmented MP4 piece that starts with a key frame and decodes alone |
| tile | The canvas that shows one file |
| on time | In a play, at most 1 % of the display refreshes show an older frame than the clock asks for, and at least 90 % of the frames that the screen could show are drawn (at most one for each refresh). This is looser than "no late frame" (Q1693), because the Electron run of 12 own H.264 files at 1080p drew 374 of 400 [M][A 14] |

### 1.3 Not in this spec

- Web hosting: the copy that is made in advance, its sizes, login. It gets its own spec [D P20].
- The timing track of SkellySync, and files with different lengths in FreeMoCap processing.
- The Electron package of the SDK (window, start and stop of the server). It gets its own spec [A 1].
- Audio of our own recordings, until the recorder writes it.
- The live preview. Section 7.6 only keeps the decode and draw code usable for it [D].
- Zoom, frame export, an A-B loop, editing.

## 2. What goes from the disk to the screen

| File | The server | On the wire | The page |
|---|---|---|---|
| Own recording, JPEG | reads the stored bytes [D P10] | one JPEG for each frame | decodes the JPEG |
| Own recording, H.264 (both forms) | re-wraps [D P11] | one segment for each key frame and the frames that need it. All-intra: one frame for each segment [D] | decodes H.264 with WebCodecs |
| Other video | converts to H.264 with a key frame every 15 frames [D] | segments of 15 frames | decodes H.264 with WebCodecs |

- The server never converts an own recording, at any size [D 2026-12-25].
- The file on the disk never changes. The player and the server write nothing to a recording folder.
- There is no private file format on the wire or in a cache [D P4]. The page has no WASM decoder [D P1]. It reads the
  MP4 pieces with its own small reader, and not with a library [D P9].
- Each new package pins each dependency to one exact version [D Q1707].

## 3. The decoder: `freemocap_sdk.media`

### 3.1 The rule

Each program of FreeMoCap that reads a finished video file uses this package, for playback and for
processing [D]. It imports no FastAPI, no OpenCV and no other FreeMoCap package. OpenCV stays in the
apps for live cameras, boards and drawing.

The package is written in Rust, with a thin Python layer that gives the interface of 3.2 [D 2026-12-26 for the server, A 21 for the decoder].
The player server and the programs that process frames use the same reader and the same decoder in it. So there is one path for each file.
This replaces PyAV [D 2026-12-25]. The tests still use PyAV, as a second program that checks the first.

### 3.2 The interface [A 2]

```python
class VideoFile:                       # one video file of any kind
    def __init__(self, path, *, threads: int | None = None): ...
    info: VideoInfo                    # upright width and height, rotation, codec, pixel format,
                                       # colour range and matrix, nominal rate
    frame_count: int
    times_ns: np.ndarray               # int64, one for each frame
    has_time: np.ndarray               # bool: False where a frame has no time; times_ns is then 0
    strict_times_ns: np.ndarray        # for processing: always going up (SFF-782); 0 where has_time is False
    times_known: bool                  # False: the times are estimated (3.4)
    key_frames: np.ndarray             # bool, one for each frame
    def read(self, index: int) -> Frame                     # exactly this frame; IndexError outside the file
    def frames(self, start=0, stop=None, *, errors="raise") -> Iterator[Frame | None]  # in order, the fast path
    def close(self) -> None            # also a context manager

class Frame:                           # stays the same when the decoder goes on or the file is closed
    index: int
    time_ns: int | None
    missing: bool                      # a lost frame of an own recording: the picture is black
    def bgr(self) -> np.ndarray        # upright, uint8, height x width x 3
    def rgb(self) -> np.ndarray

class FrameError(Exception):  index: int; reason: str
class OpenError(Exception):  reason: str    # not_a_video, bad_rotation, not_a_take. No file: FileNotFoundError

def open_take(folder) -> Take          # an own recording
def open_v1(folder) -> Take            # a FreeMoCap v1 recording
class Take:
    cameras: list[TakeCamera]          # in the order of SFF-890
    frame_count: int                   # K (SFF-754, SFF-903)
    frame_times_ns: np.ndarray         # T_k of OLD 7.2 or of SFF-904
    state, manifest, unfinished, warnings   # as in OLD 4.4
    def close(self) -> None            # also a context manager
class TakeCamera(VideoFile):           # times, flags and byte positions come from the timing file
    name, label, tile_label, state, reason, warnings, dead_from, damaged_at, torn_bytes, fit   # as in OLD 4.4 and 6
    rows: int                          # the rows of the timing file; frame_count is the number of usable rows
    missing: np.ndarray                # bool, one for each usable row
    def stored(self, row: int) -> bytes  # the bytes of the block, checked as in OLD 6.10

class AudioTrack:                      # section 9
    def __init__(self, path, track: int): ...
    rate: int; channels: int; samples: int      # after the rule AUD-2
    def pieces(self) -> Iterator[np.ndarray]     # 10 s each, int16, samples x channels
```

### 3.3 Frames

- **MED-1** `frame_count` is the number of video frames in the file, or the number of usable rows of an own
  recording: a short file has rows with no block (SFF-754). The decoder counts with no decode. It never uses the duration, the rate or a count that a header claims.
- **MED-2** `read(k)` gives frame k in the order of display, from any position and in any call order.
  `frames()` gives each frame one time, in order. Both give the same pixels for the same k.
- **MED-3** When a frame does not decode, `read` gives `FrameError` for it and for each frame after it up to the next
  key frame, because those need it. FFmpeg gives them with wrong pixels and no error [M: the review of this spec].
  Then the frames go on with their own index. In `frames()`, `errors="raise"` ends the loop at that frame, and
  `errors="skip"` gives `None` for it and goes on. Damage that the video decoder does
  not see stays unseen: the files hold no checksum of a picture.
- **MED-4** `bgr()` and `rgb()` give the upright picture: the decoder applies the rotation of the file, or
  `display_rotation` of an own recording. A rotation that is no multiple of 90 is an error.
- **MED-5** On 8-bit video, `bgr()` gives the same bytes as OpenCV 5 with FFmpeg gives for the same file.
  Video of more than 8 bits becomes 8-bit, with no HDR mapping [D P17]. FFmpeg's conversion needs the bicubic setting for this:
  the bilinear one differs for odd sizes and for 10 bits [M]. A trial in Rust gave 200 of 200 frames equal to OpenCV [M 14.1].
- **MED-6** A frame with the flag `missing` gives black pixels and `missing` true, also when its row has no block. A program that
  processes frames can leave it out, and its frame numbers do not move.

### 3.4 Times

- **MED-7** The time of a frame of an own recording is its player time, relative to the start of the take (SFF-781).
  `strict_times_ns` is the strict player time of SFF-782, which processing uses. The time of another video is the
  time stamp of the container, minus that of frame 0. The decoder never computes a time from an index and a rate
  when the file has times.
- **MED-8** When a file has no times, or times that do not go up, the times come from the nominal rate and
  `times_known` is false. The player then shows "times estimated".
- **MED-9** Times are integers in nanoseconds.

### 3.5 Own recordings

- **MED-10** `open_take` applies the reader rules of the format for camera files, their timing files, the manifest and the capture info, also
  SFF-912 and SFF-914. The rules of OLD 6 move from the page to this package, with one change: the decoder decodes
  the block of a `missing` row of an H.264 file, because later frames can need it, and it never gives that picture. The
  package does not give the full reader result of the format (exports, Parquet, folder files) [A 2].
- **MED-18** The decoder finds the picture of a frame by the time stamp that it gave with the frame, and never by the order in which
  pictures come out (SFF-914).
- **MED-11** A take that is still being written, was cut off, or has a damaged file opens with what is
  complete at that moment. It uses no byte that comes later (OLD 5.7). The state says so (OLD 6.11). The decoder repairs nothing.
- **MED-12** A v1 recording follows the draft rules SFF-899 to SFF-906 of the format: frame k of each camera
  belongs together, and the time files give the time of k [A 3].

### 3.6 Speed and memory

- **MED-13** `frames()` is at least as fast as OpenCV on the same machine and file, with 1, 6 and 12 files open
  at the same time, on H.264, HEVC and JPEG recordings at 1080p [D]. Today's reader gives 33 frames per second on one
  1080p H.264 file and OpenCV 241 [M: a check on the same machine, 2026-12-25]. The trial in Rust, with another file: 638 against 368 with one file, 1,546 against 770 with 12 [M 14.1].
- **MED-14** `threads=None` shares the processor between the open files of the process, so that 12 files do not
  start 12 times the number of cores [A 4]. The colour conversion gets a share of the
  same threads. In a trial with PyAV and 12 files, this gave 65 to 95 threads in place of 220, and more speed [M].
- **MED-15** The peak memory with 12 files is at most 1.5 times that of OpenCV with the same files [A 5].
- **MED-16** Decode works on the CPU. On the test machine it is 3 to 5 times faster than the graphics card
  [M]. If a later version uses the card, decode and encode are both on the card, or both on the CPU [D].
- **MED-19** Each packet that goes to FFmpeg has the zero bytes after its end that FFmpeg asks for. Without them, MPEG-4 frames got wrong pixels
  in 40 of 40 runs of a trial [M].
- **MED-20** Other Python threads go on while the package reads, decodes or converts.
- **MED-21** An error inside the Rust code becomes a Python exception. It never ends the program.
- **MED-17** `close()` frees the file at once, so that Windows can rename or delete it.

### 3.7 How the package is built [A 22]

- One wheel for each system serves each Python from 3.12: Windows x64, Linux x64 and macOS on Apple chips. FFmpeg is inside, so a user installs no FFmpeg and no Rust.
- FFmpeg comes from the public builds that PyAV uses (`PyAV-Org/pyav-ffmpeg`), at one exact version with its checksum.
- Who changes the Rust code needs Rust, the C++ tools of the system, and `libclang` for the build. Who only installs an app does not.
- The part that reads, decodes and serves does not depend on Python. So a program with no Python, such as a hosted server, can use it later. This spec builds none.

## 4. The server: `freemocap_sdk.player`

### 4.1 Mounting

The player server runs inside the app's process, on its own threads and its own port [A 23]. It replaces the FastAPI router [D Q1695, P21]. The reason: frames
must not wait for the Python code of the app. In a trial, the app ran one busy Python loop while a page asked for 12 cameras at 60 frames per second (720 answers each second).
The Python server gave 23 each second. The Rust server gave all 720, and 99 % of them within 0.7 ms [M 14.1].

The app gives `resolve(recording_id)`. It returns the recording: a take folder, a v1 folder, or a list of video files, each with an optional offset and speed
factor. An unknown ID gives `None`. The page never sends a path. The app decides which folders a user can open. The app tells its page the `url`.

```python
@dataclass
class Source:                  # what resolve() returns
    name: str
    folder: Path | None = None         # a take folder or a v1 folder
    files: list[SourceFile] = ()       # or other videos, in the order of the tiles
@dataclass
class SourceFile:
    path: Path; label: str; offset_ns: int = 0; speed: float = 1.0

player = PlayerServer(resolve, host="127.0.0.1", port=0, allowed_origins=["http://localhost:5176"], allowed_hosts=None)
player.url                             # for example http://127.0.0.1:50123; port 0 takes a free one
player.release(recording_id); player.close()     # also a context manager
```

### 4.2 Addresses

All are below `url`. `<file>` is the version ID of 4.3.

| Address | Answer |
|---|---|
| `/<recording>` | The description (4.4) |
| `/<recording>/<file>/table.json` | The frame table (4.5) |
| `/<recording>/<file>/source/frame/<n>.jpg` | The stored JPEG of row n. Only for a JPEG camera file |
| `/<recording>/<file>/<width>/frame/<n>.jpg` | A JPEG that the server makes. Only for PLY-1 |
| `/<recording>/<file>/<size>/init.mp4` | The start of the MP4: the decoder settings |
| `/<recording>/<file>/<size>/<k>.m4s` | Segment k |
| `/<recording>/<file>/audio/<track>/<k>.wav` | 10 seconds of sound (section 9) |
| `/<recording>/<file>/audio/<track>/peaks.json` | The data to draw a waveform (section 9) |

`<size>` is `source` for an own recording. For a converted file, and for each picture of PLY-1, it is a width of the list 320, 640, 960, 1280, 1920 [D P23].
A converted picture is never larger than the source and never larger than 1920x1080 [D P25]. Its shape does not change, and each side is rounded down to an even number.

### 4.3 Answers that never change

- **SRV-1** `<file>` is made from the relative path, the size and the change time of the video and of its timing
  file, their file IDs on the disk, the frame table that the server read, and the version of the converter. When one changes, the ID changes
  [D P15]. The file ID covers a replacement with the same size and change time. The table covers a take that grows while the server reads it
  [M: the server tests]. The ID shows no path. The server makes it when it answers the description, and it reads the size and the
  change time before the content. It checks the files again at each request. The server keeps the file ID of the disk and
  the size. A file of an unfinished take with the same file ID on the disk that is not shorter is the same file: the server serves only the old size. Each other change,
  and each `<file>` that the server does not know, gives `file_changed`. So does a recording for which the app now names another folder, from the next call of `resolve` (SRV-19).
  An old address of a take that grew or finished keeps its frames and its times.
- **SRV-2** The same address always gives the same bytes. It also does so when the server makes the answer again, or
  after a restart on the same machine. The answer has `Cache-Control: public, max-age=31536000, immutable`. So a
  cache such as Varnish can sit in front with no change of the player [D].
- **SRV-3** The description and each error have `Cache-Control: no-store`.
- **SRV-4** The page asks with `cache: 'no-store'`, unless the app sets `httpCache: true` (7.2): a JPEG recording gives about
  120 MB each second, and the browser would write it to its disk cache [A 6].

### 4.4 The description

JSON: the name; `timeline` (`take` or `mixed`, 6.1); `accuracy` (`frame_accurate` only when each file has a valid timing
file, else `best_effort` [D Q1691]); the state and warnings of the take; and for each file: its ID, label, kind
(`jpeg`, `h264`, `converted`), upright size, rotation, colour range and matrix, nominal rate, offset, speed factor,
start and end on the time line [D P22], audio tracks, sizes, state, reason, and the reason for `best_effort`.

The start and the end are the lowest and the highest known time of the file. A file with no known time has the first time of the take for both.
`sizes` of an own H.264 file holds `source` and the widths of 4.2 up to the first one that is at least the stored width. For JPEG it holds only `source`.

A file that the server cannot open is in the list with its reason. The other files play. Appendix A gives the names.

### 4.5 The frame table

One JSON for each file [D P19], with one list for each column: the time of each frame in nanoseconds, or null; the flags
`missing` and `key`; and for segments, the first frame of each. The page finds each frame in it, and no number comes
from a rate. For JPEG, `key` is empty: the format has no key flag there.

### 4.6 Re-wrap

- **SRV-5** The pictures in a segment are the bytes of the blocks, unchanged and in order. The start of the MP4
  holds the decoder settings of the camera file, its colour range and its matrix.
- **SRV-6** Segment k starts at key row k. The page does not ask for a segment that holds only `missing` rows, and gets 404 with
  the reason `missing` when it does. The same answer comes for the JPEG of a row with no block. A row with no block is not in a segment. The `init.mp4` of a file with no block gives 404 `missing`.
- **SRV-7** The time of a picture inside a segment is its row number at the nominal rate. It is only a number to tell the pictures
  apart. MP4 cannot hold equal times or rows with no time, and it changed a gap of 5 s [M: the review of this spec]. The page takes each
  time from the table.

### 4.7 Convert

- **SRV-8** Segment k holds frames 15k to 15k + 14, and the last segment can be shorter. The first frame is the
  only key frame. There is no B-frame. Each source frame gives one frame: none is added or left out.
- **SRV-9** The picture is upright [D P16], 8-bit 4:2:0. It keeps the colour range and matrix of the source.
- **SRV-10** The encoder is libx264 on the CPU: `qp=23`, preset `veryfast`, `tune=zerolatency`, `scenecut=0`, as in the test runs [M][A 7].
  A JPEG of PLY-1 comes from the `mjpeg` encoder of FFmpeg with `qscale` 3 and full range.
- **SRV-11** A segment depends only on the file and the address, not on the requests before it.
- **SRV-12** While the page plays, the server works up to 90 frames ahead and stops there. It keeps finished
  segments in memory: at most 512 MB for all files together, the oldest go first [A 8].
- **SRV-13** When nobody asked for a file for 10 seconds, the server closes it and stops its work. `release(recording_id)`
  does so at once, for an app that wants to rename or delete the folder [A 9]. The 10 seconds count for each recording alone. An app can call
  `release` on its event loop, and it comes back at once when no request runs. A request that runs at that time still gets its right answer.

### 4.8 Errors, load and safety

- **SRV-14** An unknown recording or a changed file gives 404. A frame past the end gives 404. A frame that cannot be read
  gives 422. Each of them has JSON with a `reason`: `unknown_recording`, `file_changed`, `out_of_range`, `missing` or `damaged`. A size or an address that the
  file does not have is `out_of_range`. A recording whose folder is gone, or is no take, is `unknown_recording` at its description. A bad request never ends the server, and never hurts another file.
  When `resolve` raises an error, the answer is 500 with the reason `app_error`, and the error goes to the Python log.
- **SRV-15** The work of a request does not hold up the app: its event loop, its live WebSocket and its other Python threads go on.
- **SRV-19** The server calls `resolve` at the first request for a recording, and keeps the result until `release` or until the 10 idle seconds of SRV-13 are over.
  An app that takes a recording back, or gives its ID another folder, calls `release`. No other request calls Python: so the frames
  go on while the Python code of the app is busy.
- **SRV-16** A request that the page cancelled stops its work, or its result is kept for the next request.
- **SRV-18** Between requests, the server holds a file open for at most the 10 seconds of SRV-13. On Windows, nobody can replace, rename
  or delete a file in that time [M: the review of this spec].
- **SRV-17** `PlayerServer` and `create_app` get `allowed_hosts`: other host names get 400. The default is this computer only [D Q1705].
  `PlayerServer` gives CORS permission only to the pages in `allowed_origins`. `create_app`
  also gets an optional folder of built UI files, `ui_folder`, which it serves at `/` after the routes that `create_app` got [D Q1705].

## 5. Where it runs

| Where | Works | Note |
|---|---|---|
| Electron on the same computer | yes, the main case | |
| Chrome and Firefox, page from `localhost` | yes | Firefox has limits (section 10) |
| The installed app, server on another computer of the LAN | yes, by design | Checked in Electron 45.3.4: a page of the app's own scheme can fetch from a plain `http` address and still has the decoders. Not checked with two computers [NV] |
| A browser, page from `http://<another computer>` | **no H.264** | A browser gives `VideoDecoder` and `ImageDecoder` only to `https` or `localhost` pages. Checked in Electron 45.3.4 |
| Tauri on Windows | by design [D Q1687] | Tested later |
| macOS, Safari engine | by design: the JPEG path falls back to `createImageBitmap` [D P13] | Promised only after tests there |

- **PLY-1** When the page has no `VideoDecoder`, or `isConfigSupported` says no, a tile with an H.264 or converted file asks the server for
  JPEGs of that file [D P12]: `<width>/frame/<n>.jpg`, with the width of the tile (PLY-18). It is slower, and the tile says "server decode".
  This is the only case in which the server decodes an own recording. It converts no file [A 10]. For an own recording this JPEG has the stored
  orientation, and the page turns it. A width above the source gives the size of the source. A `missing` row gives 404 `missing`.
- **The LAN is not open in the first version.** The server answers only this computer, because this spec has no login, and a recording
  shows a person. The design and the sizes are made for a gigabit LAN, as the owner said, and T-PLY-14 tests it. The switch that opens it for
  users comes with an access code, in its own short spec [A 11].

## 6. Time

### 6.1 One time line

One clock holds the time for all files. No tile has its own clock. There are two kinds of time line:

| | `take`: an own recording, a v1 recording | `mixed`: other files together |
|---|---|---|
| Steps and frame number | the rows: frame k is row k of each camera | the frames of a reference file: by default the one with the highest rate [D P5]. Before its first and after its last frame, the number stays at that frame, and a step goes to the nearest frame of it |
| Length | from T_0 to T_(K-1) | from the first frame of the first file to the last frame of the last file [D P6] |
| Start of each file | from its timing file | `offset` + time × `speed`, from the app [D P7, P24] |
| Before the start, after the end of a file | does not occur | black and "Not started"; the last picture and "Ended" [D P6] |

Only SkellySync gives an offset or a speed factor [D P26]. The player has no control for them.

### 6.2 Which frame a tile shows

- **PLY-2** A tile shows the last frame whose time is at or before the clock (SFF-783). For an own recording, the
  rules of OLD 7.2 and 7.3 stay: `missing` rows, a dead camera, equal times, and the marks. For a v1 recording, each tile shows
  row k, with k the largest row whose T_k is at or before the clock. It never chooses a camera by its own time (SFF-903, SFF-906).
- **PLY-3** The player never computes a frame from a rate.
- **PLY-4** Play, pause, end, loop, step, seek and speed work as in OLD 7.4 and 7.5, except that tiles draw together (6.3). The speeds are 0.1, 0.25, 0.5, 1, 1.5, 2,
  4 and 8.

### 6.3 Lockstep [D Q1701, Q1704]

- **PLY-5** All tiles change together, in one display refresh. At each refresh, the player draws the newest moment that is not after
  the clock and for which the picture of each tile is ready. It never goes back, except after a jump back.
- **PLY-6** Thus a late frame holds all tiles. The late tile shows a loading sign over its last picture. When the frame arrives, all tiles jump
  together to the newest moment that is ready. While it is behind, the player asks for frames ahead of the clock, not for those that it passed, and the
  state `behind` is true. So it always goes on.
- **PLY-7** While the user drags the time bar, or after a jump, the target is one moment for all tiles. The newest target wins. The player finishes
  the set that it loads, draws it, then goes to the newest target. It always ends on the exact last target. This replaces the drag of OLD 7.5, where each tile went alone.
- **PLY-8** A tile that failed (file not readable, frame damaged, decoder failed) does not hold the others back [A 12]. A request with no answer after 10 s is cancelled, and the tile fails with "Read error" [A 20]. The
  player asks again at the next jump or play.
- **PLY-9** The loading sign shows after 200 ms, so that it does not flash [A 13].

### 6.4 Only what the screen can show [D]

- **PLY-10** During play at each speed, for JPEG and all-intra H.264, the player asks only for the frames that a refresh will show. It
  measures the refresh rate and chooses by time. In slow motion it leaves nothing out.
- **PLY-11** Pause, step and scrub always give the exact frame.
- **PLY-12** 15-frame H.264 is always decoded in full. No lower rate exists.

## 7. The player: `@freemocap/player`

### 7.1 Layers

`source` (asks the server) → `decode` (JPEG or H.264 to a picture) → `tile` (draws) and, above them, `clock`. The decode
and tile layers do not know where bytes come from. The source layer does not know the clock.

### 7.2 The interface

The interface `TakePlayer` of OLD 4.4 stays, with these changes:

```ts
openPlayback(url: string, options?: PlaybackOptions): Promise<Player>   // url: the address of the description

interface PlaybackOptions {
  initialFrame?: number;                 // default 0
  httpCache?: boolean;                   // default false (SRV-4)
  texts?: Partial<TileTexts>;
}

interface Player {                      // as TakePlayer of OLD 4.4, and:
  setReference(fileIndex: number): void;          // mixed time line only
  setAudible(fileIndex: number, track: number, on: boolean): void;
  on(event: 'drawn', f: (e: DrawnEvent) => void): () => void;
}
interface DrawnEvent {                  // after all tiles of one refresh are drawn
  time: number; frame: number;
  files: { row: number | null; time: number | null }[];
}
```

The state is `PlayerState` of OLD 4.4 with `behind: boolean`, `server: 'ok' | 'lost'`, `accuracy`, `timeline`, `reference`, and for each
file `start`, `end`, `accuracyReason`, `path: 'jpeg' | 'h264' | 'server_decode'` and `audible`.

- **PLY-13** `drawn` comes in the same refresh as the pictures, one time for each change. A host that draws its 3D view in this
  event shows the same moment in the videos, the frame number and the 3D view. A new
  picture size of the same frame (PLY-18) sends no `drawn`. `time` and `frame` are those of the drawn moment, also in the state. Pause stops at the drawn
  frame. Play ends only when the last frame is drawn.
- **PLY-14** The state has the start and end of each file on the time line. The player draws no lanes [D P22].
- **PLY-27** The ready component shows "Frame-accurate" only when each file has a valid timing file. Else it shows "Best effort", and each
  tile shows its reason [D Q1691].

### 7.3 Decode

- **PLY-15** JPEG: `ImageDecoder`, or `createImageBitmap` where it does not exist. While it plays, the picture is decoded at the size of the
  tile. This brings 12 tiles of 1080p from 90 % late to on time [M].
- **PLY-16** H.264: `VideoDecoder`, from the key frame of the segment. The colour range and the matrix come from the description. After a decode error, the player makes a new
  decoder. The tile keeps its last picture with "Damaged at frame N" up to the next key row.
- **PLY-17** A step forward inside a segment decodes only the next frame. A step back uses the pictures that are still there, else it
  decodes from the key frame. When the decoder holds a picture back, the player decodes from the key frame. The study did not
  build this [NV].
- **PLY-28** The player has at most 5 requests at a time, and at most 2 for one file: a browser gives 6 connections to one server, and the app needs
  one. So a file that does not answer cannot stop the others. A request for the current target goes before a request ahead of time. The study had no
  such limit, so the numbers of section 10 must be measured again with it [NV][A 15].
- **PLY-18** For a converted file, the player asks for the smallest width that covers the tile on the screen. When the
  picture stands still for 300 ms [A 16], or the tile is enlarged, it asks for the full size of the same frame [D].
- **PLY-19** Each decoded picture is closed when it leaves the tile or the queue. The limits of OLD 9.4 stay. After `close()`, no picture
  and no decoder is open.

### 7.4 The tile

The tile of OLD 8 moves with its interface, texts, colours and overlay callback. Changes:

- **PLY-20** The size that a host gets for its overlay is always the upright size of the source, also when the picture was
  decoded smaller. So a skeleton lands on the same place at each size.
- **PLY-21** New marks: "Not started" and "Ended", last in the order of OLD 8.3. The loading sign is no mark and can show together with one.
  "Server decode", "Times estimated" and "No audio" go into the detail text of the tile.

### 7.5 When something fails

- **PLY-22** Each control always works, also after an error. A label never becomes "Retry".
- **PLY-23** When the server stops, the play pauses at the drawn frame, and the tiles keep their pictures and show "Loading". The player asks again after 0.5, 1, 2 and then
  every 5 seconds. When the server is back, the player loads that frame, and a normal click plays on, with no page refresh.
- **PLY-24** An answer from before a reconnect, or for a set that the player no longer loads, is dropped.
- **PLY-25** After an answer `file_changed`, the player reads the description again and keeps the frame number. It does so at most one time each second.
- **PLY-26** A 13th file opens with a warning. It is not refused [D Q1693].

### 7.6 For the live preview later

The exports `Tile` and `FrameDecoder` take a picture payload (`jpeg` or `h264`) from any place. All-intra H.264 needs only the bytes of one
frame and the decoder settings. The preview is no part of this work [D].

```ts
type Payload = { kind: 'jpeg'; bytes: Uint8Array }
             | { kind: 'h264'; settings: H264Settings; frames: { bytes: Uint8Array; key: boolean; id: number }[] };
interface H264Settings { codec: string; description: Uint8Array | null; fullRange: boolean; matrix: number }
class FrameDecoder {                      // one for each tile; no clock and no fetch inside
  decode(p: Payload, want: number, size?: { width: number; height: number }): Promise<VideoFrame | ImageBitmap>;
  close(): void;
}
```

## 8. The ready component: `@freemocap/player/react`

`<PlayerView player={player} />`: the tile grid and the controls that the players of SkellyCam have today, F1 to F15 and F17 to F20 of OLD 3.1. A host can
hide the controls, add buttons, give its own texts and draw on each tile. It uses the colour variables of the host. It imports no
style system: that moves to the SDK in its own work.

## 9. Audio, for SkellySync [D P27 to P35]

- **AUD-1** The server decodes each audio track and gives WAV pieces of 10 s: 16-bit, with the sample rate and the channels of the
  source. Each track has its own address. The first track is the default. The server decodes a track one time, from its start, into WAV files in a
  temporary folder outside the recording, and deletes them at `release` or after the idle time of SRV-13. So a piece is the same each time, and a long file does not fill the memory [A 17].
- **AUD-2** Sample 0 is the moment of the first video frame. When the sound starts later, silence comes first. When it starts earlier, the
  part before the picture is cut. SkellySync measures its lags with this same function. Today it does not, and it can lose this gap [M].
- **AUD-3** The pieces join with no gap, no overlap and no click, also at a sample rate that differs from that of the sound card, and at a speed
  factor.
- **AUD-4** The page plays through the Web Audio API. While sound plays, the audio clock leads the video. Until the browser lets sound start, and on a
  computer with no sound device, the normal clock leads and the video plays.
- **AUD-5** The app chooses which files are heard. Several can be mixed, each with its offset and speed factor.
- **AUD-6** Sound plays only at speed 1. Scrub, step and each other speed are silent.
- **AUD-7** A file with no audio plays with the mark "No audio". It is no error.
- **AUD-8** `peaks.json` holds the lowest and the highest sample of each 10 ms, for each channel [A 18]. SkellySync draws it, the player does not.

## 10. What we promise

On the Windows test machine, with 12 files, a page on the same computer and tiles that share one screen. These numbers are proposals [A 14]. The owner decided
12 files for own recordings only (P18), before the tests ran.

| Case | Electron and Chrome | Firefox | Measured, 12 files unless it says other [M] |
|---|---|---|---|
| Own JPEG, 1080p at 30 | on time | on time | 0 % late in all three |
| Own 15-frame H.264, 1080p at 30 | on time | no promise | Electron and Chrome 0 %. Firefox 97 to 99 % |
| Own all-intra H.264, 1280x800 at 120 | on time with 6 files | no promise | Electron: 6 files 0 %, 12 files 11 %. Chrome: 2 files on time. Firefox: 2 files 98 %, before PLY-10 |
| Other video, 1080p at 30, tile size | on time | on time | 0 % in all three |
| Other video, 1080p at 60, tile size | on time | reported | Electron 0 %. Not run in Chrome and Firefox |

- Jump to a random frame, all 12 tiles drawn, half of the jumps: at most 50 ms for own JPEG, 350 ms for own H.264, 150 ms for
  converted files at tile size. Measured in Electron: 15, 254 and 109 ms.
- A wrong frame in a seek, step, drag or play is always a failure. The study found none in Electron and Chrome. In Firefox it could check only JPEG.
- Reported, not promised: 1080p at 60 of own recordings, speeds above 1, Ubuntu, and the number of H.264 files that Firefox plays on time.
- **Over a gigabit network:** 12 JPEG files of 1080p at 30 need 964 Mbit/s. That is the limit of the link, so they can be late. 12 at 720p need 477, 12
  H.264 at 1080p need 140. The owner knows this limit.

## 11. Tests

The tests exist and fail before the code. Each test video is made at run time or is a golden folder of skellyspecs. Each frame carries its number as a
pattern of bars. The check reads the bars from the decoded picture before the tile draws it, through a test hook, and converts it to RGBA first. So it works
in Firefox too, which the check of the study did not. A test never reads a tile canvas back during a play, because that makes the canvas slow (OLD 8.3).
"No growth" means: after a warm-up of 10 % of the rounds, the memory at the end is at most 5 % or 20 MB higher, the larger of the two.

### 11.1 The decoder

| ID | Test | Pass |
|---|---|---|
| T-MED-1 | Pixels: H.264, HEVC, MPEG-4, VP9, AV1 and MJPEG, 8-bit, limited and full range; sizes with odd crops | Each frame equal to OpenCV, byte for byte |
| T-MED-2 | 10-bit H.264 and HEVC, one with HDR marks | Without HDR marks: each frame equal to OpenCV. HDR marks change no pixel, and flat areas follow the formula of BT.2020 within 3 levels: OpenCV makes HDR pictures too bright |
| T-MED-3 | Counts and times: a late start, a variable rate, B-frames, an edit list, no times, equal times | The numbers that ffprobe gives for the frames; `times_known` false only for the last two; `strict_times_ns` always goes up |
| T-MED-4 | Phone videos turned by 90, 180 and 270 | Upright, and the size is that of the upright picture |
| T-MED-5 | Jumps: 500 random reads, each key frame and its neighbours, backward through the file | The bars give the asked number each time; the pixels equal those of `frames()` |
| T-MED-6 | A file cut at 20 places; frame 20 of a file with a key frame every 15 frames damaged, so that the decoder reports it | MED-3: `FrameError` for that frame up to the next key frame, then right frames; no wrong index, no crash, no endless wait |
| T-MED-7 | Black placeholder frames in all three own forms, also a row with no block | `missing` true, black pixels, the frame numbers do not move; the frames after it in its group are right |
| T-MED-8 | The golden takes G1, G5, G18 and G19, and the tests of OLD 6 (11.3) | The rows, player times, strict times, flags, states and warnings that the format gives. The full `player` result of SFF-885 stays with its own test adapter |
| T-MED-9 | v1 folders: G15 and made folders for each code of SFF-899 to SFF-906, also unequal counts | The frame table, the times and the codes of the rules |
| T-MED-10 | Speed with 1, 6 and 12 files, against OpenCV on the same machine; the number of decoder threads | MED-13, MED-14 |
| T-MED-11 | Memory with 12 files, 1080p, 2,000 frames; open and close 1,000 times | MED-15; no growth |
| T-MED-12 | Rename and delete right after `close()`, on Windows | Works |
| T-MED-13 | The FreeMoCap sample recording: calibration, mocap and annotated videos with the old and the new reader | The same results. Runs in FreeMoCap at the switch |

T-MED-1 to T-MED-9 and T-MED-12 run in CI on Windows, Ubuntu and macOS. T-MED-10 and T-MED-11 run by hand on a quiet machine.

### 11.2 The server

| ID | Test | Pass |
|---|---|---|
| T-SRV-1 | JPEG route on each row of G1, G18 and G19 | The stored bytes; 404 `missing` for a row with no block |
| T-SRV-2 | Re-wrap of both H.264 forms, also with equal times, rows with no time and a gap of 5 s | The pictures in each segment are the stored bytes; FFmpeg decodes each segment alone to the frames of the file; SRV-6, SRV-7 |
| T-SRV-3 | Convert, each kind of other video, each width | Each frame shows the bars of its source frame; rule SRV-8; shape and size as 4.2 |
| T-SRV-4 | Colour: a grey ramp, limited and full range, own and converted | At most 3 levels from the source after the page draws it, in each browser |
| T-SRV-5 | Each address two times, in another order, and after a restart; the headers of each answer | The same bytes; SRV-2, SRV-3 |
| T-SRV-6 | After `release()`: a file replaced, shorter or gone; a finished take whose file got longer. An unfinished take that grows, also after 10 s idle | A new ID, or 404 `file_changed` at the old address; never bytes of the new file. The growing take keeps its frame count |
| T-SRV-7 | `..`, an absolute path, an encoded path, another recording's file ID | 404; no byte of another file |
| T-SRV-8 | A wrong `Host`; a page of a foreign origin; both for the player and for `create_app` | 400; no CORS permission |
| T-SRV-9 | 12 files play while a WebSocket sends 30 messages each second; the page cancels half of its requests | No message more than 100 ms late; SRV-16 |
| T-SRV-10 | Idle for 10 s; `release()` | The files can be renamed and deleted on Windows; no thread is left; the temporary audio files are gone |
| T-SRV-11 | A play of 10 minutes of 12 converted files; then a page that stops asking | Kept segments at most 512 MB; no growth; the server works at most 90 frames ahead |
| T-SRV-12 | The description and the table of G1, G19, a v1 folder and a mixed set | Appendix A: each name, type and value |
| T-SRV-13 | A bad size, a frame past the end, a damaged frame, an unknown recording, an error in `resolve`, a recording that the app takes back | The status and `reason` of SRV-14; the next good request works |
| T-SRV-14 | `create_app` with a UI folder | The UI at its address, no file outside it |
| T-SRV-15 | Audio: each piece against the full decode of FFmpeg; a sound that starts before and after the video; two tracks; no track; `peaks.json` | AUD-1, AUD-2, AUD-7, AUD-8; joined pieces equal the full track |
| T-SRV-16 | 12 files play while a thread of the app runs a Python loop with no pause | SRV-19: 600 answers in at most 5 s |

### 11.3 The player

The tests of today (OLD 12.3) move with the code:

| Tests | Where they go |
|---|---|
| T-PLAY-01 to 28, 36, 39, 74, 75, 76, 82, 83, 84 | The part that reads files becomes Python tests of the decoder. The part of 17 to 20 that chooses a frame or a mark stays a page test |
| T-PLAY-29 to 34, 37, 38, 40 to 54, 71 to 73, 80, 98, 101 to 106, 109, 125 | Page tests. 49 and 54 use the server in place of the Electron files. 50 to 54 follow 6.3 where tiles drew alone |
| T-PLAY-55 to 60, 79 | Replaced by T-SRV-1, T-SRV-5, T-SRV-6, T-SRV-7 |
| T-PLAY-65 to 70 | Replaced by T-PLY-13 |
| T-PLAY-61 to 64, 77, 78, 81, 85 to 97, 107, 108 | Stay in SkellyCam until its switch, then go or stay with the folder picker |

New:

| ID | Test | Pass |
|---|---|---|
| T-PLY-1 | Each row of the table in section 2: 500 jumps, steps by 1 and 10 both ways, six scrub paths | Each drawn frame is exact; the last target is reached |
| T-PLY-2 | Play of each row, each speed | Each drawn set is one moment, not after the clock, with the frame of PLY-2 in each tile. When `behind` is false, it is the moment of the clock |
| T-PLY-3 | One file answers 1 s late, in play and after a jump; one file is always 20 % too slow | PLY-5 to PLY-9: no tile runs ahead, all jump together, and the play always goes on |
| T-PLY-4 | One file is not readable, one frame is damaged | The other files play on |
| T-PLY-5 | Files with other lengths, rates, offsets and speed factors | Each frame equals an independent computation; "Not started" and "Ended" show |
| T-PLY-6 | 120 frames per second; the test measures the refresh rate; then pause and step; the same with 15-frame H.264 | JPEG and all-intra: at most 1.1 requested frames for each refresh. Pause and step give each frame. 15-frame H.264: each frame decoded |
| T-PLY-7 | `drawn` with a host canvas that shows the frame number | At each `drawn`, its number equals the bars of the pictures given to the tiles, one event for each change. After a pause, a screenshot agrees |
| T-PLY-8 | The overlay at each picture size and each rotation | The host mark lands on the same picture point |
| T-PLY-9 | The server stops and comes back, in play, pause and drag; a late answer of the old server | PLY-22 to PLY-24, through the visible buttons, with no refresh |
| T-PLY-10 | A browser with no `VideoDecoder`; one that refuses H.264; one with no `ImageDecoder` | PLY-1 with the right frames; PLY-15 |
| T-PLY-11 | Open and close 100 times | No open picture, decoder or request; no growth of memory |
| T-PLY-12 | Audio: a click with a flash, in two files with an offset and a speed factor. The test records the output of the audio graph and the audio time of each `drawn` | At most 20 ms between click and flash; no gap and no click at the joins; silent in AUD-6; video plays with a suspended audio context |
| T-PLY-13 | The table of section 10, 3 runs for each case | Its promises in each run. The other numbers go into the report |
| T-PLY-15 | Which sizes are asked: small tile, large tile, 300 ms still, enlarged, mixed shapes | PLY-18; the frame stays the same |
| T-PLY-16 | The requests in flight, with one file that never answers | PLY-28; the other files and an app request get answers |
| T-PLY-17 | A step forward and back inside a segment and over its edge | The exact frame, and the number of decoded frames of PLY-17; the report says in which browsers the decoder held a picture back |
| T-PLY-18 | The ready component: each mark, "Frame-accurate", "Best effort" with a reason, 13 files, a file that changed | PLY-14, PLY-21, PLY-25 to PLY-27 |
| T-PLY-14 | A page of the app's scheme with the server on a second computer | Each frame exact; own H.264 on time; the numbers are reported |

T-PLY-1 to T-PLY-12 and T-PLY-15 to T-PLY-18 run in CI on Windows and Ubuntu with Chromium and Firefox [D Q1707], and in Electron on Windows. The Chromium is the Chrome channel, because the free build of Playwright may have no H.264 [NV]. T-PLY-13 and T-PLY-14 run by hand.

## 12. Order of the work

The owner asked for one player that plays all three own formats, made in one go. That is step 1. Steps 2 and 3 are apart [A 19].

1. **The three own formats.** The decoder package, the JPEG and re-wrap routes, the player and the ready component. This is the new player that the owner asked for,
   built from the JPEG player. Done when these pass, each for own recordings: T-MED-1 to T-MED-8, T-MED-10 to T-MED-12, T-SRV-1, 2, 4 to 10, 12 to 14 and 16, and T-PLY-1 to 4, 6 to 11, 13 and 16 to 18.
2. **Other videos.** The converter, v1 recordings, the mixed time line and audio. Done when the rest of the tests passes, except T-MED-13.
3. **The switch.** SkellyCam, then FreeMoCap, then SkellySync. Each one changes its players and all of its video file reading. Then the old players and readers go. T-MED-13 decides for FreeMoCap.

An app can switch to the player after step 1 for its own recordings. A v1 recording stays on the player of today until step 2.

What the switch needs in each app:

- **SkellyCam:** its page opened a folder through Electron. Now the app tells its server which folder the user picked, and the server gives a recording ID.
  The recently opened list and its rules (OLD 5.10) stay in SkellyCam.
- **FreeMoCap:** the 3D view draws in `drawn`. Calibration, annotated videos, frame counts and tracking read with `VideoFile`. The count of a file that starts late
  is wrong today: 105 for 90 frames [M: a check on the same machine, 2026-12-25].
- **SkellySync:** gives offsets and speed factors, draws the waveforms, and measures its lags by AUD-2.

## 13. Risks and open points

- No real SkellyVision recording exists yet. The all-intra tests use made video.
- The test pictures are easy to compress. Real footage can need more bytes and time.
- Lockstep while the user drags (PLY-7) was never measured. In the study, each tile went alone to the newest target. With 12 files the drag can show fewer pictures.
- Playback and recording at the same time share one processor. This spec does not limit it. The app decides.
- The FFmpeg inside the package holds x264, which is GPL. The SDK is AGPL, so this fits. The licence texts of FFmpeg and of the Rust libraries are open work.
- An app that installs the SDK from its source needs the Rust tools of 3.7. So the apps need finished wheels before the switch. Proposed: PyPI for releases, and GitHub Releases of the fork until then. The owners of `freemocap/sdk` must agree [NV].
- The trial in Rust ran on Windows only. Wheels for Linux and macOS are not tried yet [NV].
- SkellyCam, SkellySync and FreeMoCap can hold two more copies of FFmpeg: that of OpenCV, and that of PyAV until the switch is complete. In the trial on Windows, all three worked in one program.
- Numbers that the tests still give: the file counts for Firefox (section 10), and the memory limits of MED-15 and SRV-12.

## 14. Choices of the agent

| # | Choice | Why |
|---|---|---|
| 1 | The Electron package has its own spec | The player does not need it. SkellyCam and FreeMoCap start their servers today |
| 2 | The names and the interface of the decoder; the reader for own recordings is in the same package | Playback and processing need the same frames, times and lost-frame marks. No program has a Python reader of the new format today |
| 3 | v1 recordings follow the draft rules of the format. This replaces Q1708 ("best effort") | The server reads the files now, so it can use the time files at no extra cost |
| 4, 5 | Shared threads; the memory limit | Not measured yet |
| 6 | No disk cache in the local app | It would write about 120 MB each second |
| 7, 8, 9 | Encoder settings, 90 frames ahead, 512 MB, 10 s idle | The settings of the test runs, except the 512 MB and the 10 s |
| 10 | The JPEG fallback also serves own H.264 | The fallback was decided before the rule "never convert an own recording". Without it, such a browser shows nothing |
| 11 | The LAN switch waits for an access code | A recording shows a person. The owner approved this order on 2026-12-25 |
| 12 | A failed tile does not hold the others | Else one bad file stops the whole session |
| 13 | The loading sign waits 200 ms | Else it flashes at each jump |
| 14 | The values of "on time", of the jumps, and the promise of 12 converted files | From the test runs, with some room |
| 15 | At most 5 requests together, 2 for one file | A browser gives 6 connections to one server |
| 16 | 300 ms before the full size | Not measured |
| 17 | Sound goes to temporary files | Seeking in compressed sound does not give the same samples each time |
| 18 | 10 ms for the waveform data | Enough for a waveform on a screen |
| 19 | Other videos, v1 and sound come after the own formats | The apps can use the new player sooner |
| 20 | A request fails after 10 s | Else one silent file holds all tiles for ever |
| 21 | The decoder is in Rust too | The server must read the recordings, and must decode for PLY-1 and for other videos. With PyAV beside it, there would be two readers and two decoders for the same files |
| 22 | One package for the decoder and the server; the FFmpeg builds of PyAV | FFmpeg is 24 MB in the package, and two packages would hold it twice. The server brings no Python web software now, which was the reason to keep them apart |
| 23 | An own port inside the app's process | A route of the app's FastAPI server would wait for Python. A program of its own would need a second way to ask the app for a recording, and to start and stop it |

### 14.1 The trial in Rust, 2026-12-26

On the machine of 1.1. Throwaway code in Rust (PyO3, axum, FFmpeg 9.0.2) as a Python package, in one program with OpenCV and PyAV. The server gave stored JPEGs of 225 kB (1080p) over 6
connections and had no checks of this spec. The test video for the decoder was made, 1080p H.264. The Python server for the comparison was the throwaway server that proves the tests.

## Appendix A. The JSON

Times are whole numbers of nanoseconds, as JSON numbers, which are exact up to 104 days. For `take`, all times are relative to the start of the take, so T_0 can
differ from 0. For `mixed`, `time` is relative to frame 0 of the file. `sizes` holds the widths for this file, and for own H.264 `source` and the widths of PLY-1.

```ts
interface Description {
  version: 1; id: string; name: string;
  timeline: 'take' | 'mixed'; accuracy: 'frame_accurate' | 'best_effort';
  frameTimes: number[] | null;            // T_k for 'take'; null for 'mixed'
  state: string; warnings: string[];      // the texts and codes of OLD 4.4
  manifest: string | null; unfinished: boolean;   // the state of the manifest; the mark "Unfinished"
  files: {
    id: string | null;                    // null: the file cannot be opened
    name: string; label: string; tileLabel: string;   // the long and the short text of OLD 8.4
    kind: 'jpeg' | 'h264' | 'converted';
    width: number; height: number;        // upright
    rotation: 0 | 90 | 180 | 270;         // what the page turns; 0 for 'converted'
    codec: string | null;                 // for VideoDecoder, for example 'avc1.640028'
    fullRange: boolean; matrix: number;   // the number of the H.264 standard; 2 is unknown
    nominalRate: [number, number] | null;
    offsetNs: number; speed: number; startNs: number; endNs: number;
    sizes: ('source' | number)[];
    audio: { track: number; rate: number; channels: number; samples: number; pieces: number }[];
    state: string; reason: string | null; accuracyReason: string | null;
    deadFrom: number | null; damagedAt: number | null;
    rows: number; missingRows: number; tornBytes: number; fit: boolean; warnings: string[];
  }[];
}
interface FrameTable {                    // table.json: one entry for each frame in each list
  time: (number | null)[];                // before offset and speed
  missing: number[]; key: number[];       // the frame numbers that have the flag
  segments: number[] | null;              // the first frame of each segment; null for JPEG
}
interface Peaks { stepNs: number; min: number[][]; max: number[][] }   // [channel][step], int16
interface Problem { reason: string }
```

The time of a frame on the time line is `offsetNs + time * speed`.
