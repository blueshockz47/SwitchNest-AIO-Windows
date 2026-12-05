# SwitchNest AIO FTP engine preview

This source preview replaces the FTP transfer worker in the v1.0.1-Beta Windows app.
It retains the existing Explorer-style panes, queue, and Homebrew Manager. No
hotspot, DNS, HTTP, updater, or release configuration was changed.

## What changed

- One authenticated control session per console in the existing desktop queue.
  The worker owns it until data I/O and the final reply complete.
- Explicit binary transfer mode before each data command, even after a text
  listing. Buffered data, throttled progress and a bounded stall timeout.
- Cancel interrupts the data socket as well as the control socket. Waiting
  jobs survive cancellation. Queue jobs stay bound to the original FTP endpoint.
- Retry resumes an owned download only if the endpoint, path, size and
  modification time agree. If the server cannot provide metadata or rejects
  the resume offset, the owned partial starts over. Move aside older or
  unrecognized partials yourself rather than assuming ownership.
- Uploads stage under unique names. The final name is checked both before
  transfer and before committing. Uploads do not resume; a lost rename
  response is reported as unknown and is not automatically retried.
- Local downloads are published without replacing an existing file.
  A completed name is not exposed until the transfer has finished.

## Limits

This is plain FTP for trusted local networks, not an FTPS or SFTP client. The
queue intentionally transfers one file at a time for console compatibility.
FTP has no portable atomic no-replace remote rename. Avoid simultaneous
writers to the same remote directory. When size or time is unavailable, the
engine relies on the server's transfer result; that is not a content hash.
FTP metadata cannot prove that a remote file with the same size and timestamp
was not replaced. Do not edit files on the server during a transfer.

## Verify and build

From this source directory, run the regression suite:

```powershell
py -3.13 -m pip install -r requirements-ftp-test.txt
py -3.13 -m unittest discover
```

The loopback fixture runs only on localhost. Then run the included
`Build-EXE.ps1` on Windows with Python 3.13 x64. Keep the helper and bundled
runtime together. For a first console check, use a disposable folder,
transfer one large file in each direction, confirm matching SHA-256 values,
and check cancellation and a resumed download after reconnecting.

## Homebrew catalog update

The Homebrew page displays original project artwork where available, with
category placeholders when artwork is missing. Thumbnails load in the
background for visible cards and are cached locally. Known icons are read
from pinned upstream paths; other cards can use conventional icon files in
their own GitHub repository. A verified NRO you download in the app can also
supply its own embedded icon.

**All** puts published SwitchNest apps first: NS2xSNES9x, NS2xUSBDirect,
and NS2xZilla. They also appear in their normal categories. Neither
artwork nor a catalog listing verifies a package or changes install checks.
