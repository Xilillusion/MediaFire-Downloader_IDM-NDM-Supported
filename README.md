# MediaFire-Downloader_IDM
Download multiple files from MediaFire directly or using Internet Download Manager (IDM) or Neat Download Manager (NDM).

- **config.json**: initial URL file, save directory and IDM path.
- **urls.txt**: initial MediaFire URLs, one per line.

## Usage
Run `python Mediafire_Downloader.py` from the project directory. Enter or edit
the MediaFire URLs in the window, one per line, and select a download method.
For direct downloads or IDM, select a save directory; for IDM, also choose the
executable with **Browse**. For Neat Download Manager, start Neat first and set
its download directory in Neat's own settings. The save directory in this window
does not apply to Neat. Click **Download** to process the URLs and view progress
and errors in the window. IDM and Neat manage completion of submitted downloads.
If Neat does not confirm a submission, check its download list before retrying.

The window initially loads paths from `config.json` and URLs from `urls.txt`.
Changes made in the window apply to that run and do not overwrite either file.

## Prerequisites
- Install Python dependencies with `pip install -r requirements.txt`.
- Tkinter (included with most Python installations)

## Acknowledgment
None
