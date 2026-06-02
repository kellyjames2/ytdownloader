# YouTube Video Downloader

A web application that allows users to download YouTube videos with quality selection.

## Features

- **Simple Interface**: Clean and modern web interface
- **Quality Selection**: Choose from multiple video qualities
- **High Quality Downloads**: Download videos in the best available quality
- **Real-time Info**: Fetch video information before downloading
- **Responsive Design**: Works on desktop and mobile devices

## Installation

1. Install Python dependencies:
```bash
pip install -r requirements.txt
```

2. Run the application:
```bash
python app.py
```

3. Open your browser and navigate to `http://localhost:5000`

## PythonAnywhere

Use `app.py` as the Flask app file. In the PythonAnywhere WSGI config, import the Flask app object:

```python
from app import app as application
```

Install dependencies into your PythonAnywhere virtual environment with `pip install -r requirements.txt`.

## Usage

1. Paste a YouTube video URL in the input field
2. Click "Get Info" to fetch video information
3. Select your preferred video quality from the available options
4. Click "Download Video" to download the video

## Requirements

- Python 3.7+
- Flask
- yt-dlp
- flask-cors
- FFmpeg available on the server for formats that need video/audio merging

## Notes

- This application is for educational purposes only
- Please respect YouTube's Terms of Service
- Some videos may be restricted due to region or age limitations
