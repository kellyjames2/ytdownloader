from flask import Flask, request, jsonify, send_file, Response
from flask_cors import CORS
import yt_dlp
import os
import tempfile
import re
import json
import shutil
import time

app = Flask(__name__)
CORS(app)


def resource_path(relative_path):
    """Resolve project files relative to this app."""
    return os.path.join(os.path.dirname(__file__), relative_path)


ffmpeg_path = shutil.which('ffmpeg')

# Global progress tracking
download_progress = {
    'status': 'idle',
    'progress': 0,
    'speed': 0,
    'eta': 0,
    'total_bytes': 0,
    'downloaded_bytes': 0,
    'error': None
}

# Configure yt-dlp options
ydl_opts = {
    'format': 'best',
    'quiet': True,
    'no_warnings': True,
    'extractor_args': {
        'youtube': {
            'player_client': ['android', 'web']
        }
    },
    'http_headers': {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36',
        'Accept-Language': 'en-US,en;q=0.9',
    }
}
if ffmpeg_path:
    ydl_opts['ffmpeg_location'] = ffmpeg_path


def format_download_error(error, action):
    """Return a user-friendly error for common hosting/network failures."""
    message = str(error)
    if 'Tunnel connection failed: 403 Forbidden' in message or 'ProxyError' in message:
        return (
            f'YouTube {action} failed because this server cannot reach YouTube. '
            'On PythonAnywhere free accounts, outbound internet access is limited '
            'to allowlisted sites and YouTube is blocked by the proxy. Use a paid '
            'PythonAnywhere account or deploy on a host with unrestricted outbound '
            'internet access.'
        )
    return f'YouTube {action} error: {message}'


def progress_hook(d):
    """Progress hook for yt-dlp"""
    global download_progress

    if d['status'] == 'downloading':
        downloaded = d.get('downloaded_bytes', 0)
        total = d.get('total_bytes', 0)

        if total > 0:
            progress = (downloaded / total) * 100
            progress = min(99.9, max(0, progress))
        else:
            progress_str = d.get('_percent_str', '0%').strip().rstrip('%')
            try:
                progress = float(progress_str) if progress_str else 0
            except (ValueError, TypeError):
                progress = 0

        download_progress.update({
            'status': 'downloading',
            'progress': progress,
            'speed': d.get('_speed_str', '0 B/s'),
            'eta': d.get('_eta_str', 'calculating...'),
            'total_bytes': total,
            'downloaded_bytes': downloaded,
            'error': None
        })
    elif d['status'] == 'finished':
        download_progress.update({
            'status': 'finished',
            'progress': 100,
            'error': None
        })
    elif d['status'] == 'error':
        download_progress.update({
            'status': 'error',
            'error': d.get('error', 'Download failed')
        })

def is_valid_youtube_url(url):
    """Check if the URL is a valid YouTube URL"""
    pattern = r'^(https?://)?(www\.)?(youtube\.com/(watch\?v=|embed/|v/)|youtu\.be/|youtube\.com/playlist\?list=)[\w-]+'
    return re.match(pattern, url) is not None

@app.route('/api/video-info', methods=['POST'])
def get_video_info():
    """Get video information including available formats"""
    try:
        data = request.get_json()
        url = data.get('url')

        if not url or not is_valid_youtube_url(url):
            return jsonify({'error': 'Invalid YouTube URL'}), 400

        # Fast extraction options
        info_opts = {
            'quiet': True,
            'no_warnings': True,
            'no_check_certificate': True,
            'socket_timeout': 10,
            'retries': 1,
            'extract_flat': False,
        }

        with yt_dlp.YoutubeDL(info_opts) as ydl:
            info = ydl.extract_info(url, download=False)

        # Extract available formats
        formats = []
        seen_resolutions = set()

        for fmt in info.get('formats', []):
            # Include video-only formats (high quality) and combined formats
            if fmt.get('vcodec') != 'none':
                resolution = fmt.get('resolution', 'Unknown')
                height = 0

                # Extract height from resolution for sorting
                if resolution != 'Unknown' and 'x' in resolution:
                    try:
                        height = int(resolution.split('x')[1])
                    except:
                        pass

                # Skip duplicate resolutions to avoid clutter
                resolution_key = f"{height}_{fmt.get('fps', 0)}"
                if resolution_key in seen_resolutions:
                    continue
                seen_resolutions.add(resolution_key)

                # Only include formats with reasonable quality (720p and above, or all if limited options)
                if height >= 720 or len(formats) < 5:
                    format_info = {
                        'format_id': fmt.get('format_id'),
                        'ext': fmt.get('ext', 'mp4'),
                        'quality': fmt.get('format_note', f"{height}p"),
                        'resolution': resolution,
                        'fps': fmt.get('fps', 0),
                        'filesize': fmt.get('filesize'),
                        'vcodec': fmt.get('vcodec', 'unknown'),
                        'acodec': fmt.get('acodec', 'unknown'),
                        'url': fmt.get('url')
                    }

                    # Mark if audio is separate and create proper format string for merging
                    if fmt.get('acodec') == 'none':
                        format_info['quality'] += " (video only)"
                        format_info['needs_audio'] = True
                        # Create format string that includes best audio
                        format_info['format_id'] = f"{fmt.get('format_id')}+bestaudio"
                    else:
                        format_info['needs_audio'] = False

                    formats.append(format_info)

        # Sort formats by resolution and FPS
        formats.sort(key=lambda x: (
            int(re.search(r'(\d+)', x['resolution']).group(1)) if re.search(r'(\d+)', x['resolution']) else 0,
            x.get('fps', 0)
        ), reverse=True)

        return jsonify({
            'title': info.get('title', 'Unknown'),
            'thumbnail': info.get('thumbnail', ''),
            'duration': info.get('duration', 0),
            'uploader': info.get('uploader', 'Unknown'),
            'formats': formats[:10]  # Limit to top 10 formats
        })

    except yt_dlp.DownloadError as e:
        return jsonify({'error': format_download_error(e, 'extraction')}), 500
    except Exception as e:
        return jsonify({'error': f'Failed to extract video info: {str(e)}'}), 500

@app.route('/api/progress')
def progress_stream():
    """SSE endpoint for download progress"""
    def generate():
        last_progress = -1
        consecutive_same = 0
        while True:
            current_progress = download_progress.get('progress', 0)
            try:
                current_progress = float(current_progress) if current_progress else 0
            except (ValueError, TypeError):
                current_progress = 0

            if current_progress != last_progress or download_progress['status'] in ['finished', 'error', 'starting']:
                yield f"data: {json.dumps(download_progress)}\n\n"
                last_progress = current_progress
                consecutive_same = 0
            else:
                consecutive_same += 1

            time.sleep(0.5)
            if download_progress['status'] in ['finished', 'error']:
                yield f"data: {json.dumps(download_progress)}\n\n"
                break

    return Response(generate(), mimetype='text/event-stream')

@app.route('/api/download', methods=['POST'])
def download_video():
    """Download video with selected quality"""
    try:
        data = request.get_json()
        url = data.get('url')
        format_id = data.get('format_id')
        
        if not url or not format_id:
            return jsonify({'error': 'URL and format_id are required'}), 400
        
        # Reset progress tracking
        global download_progress
        download_progress = {
            'status': 'starting',
            'progress': 0,
            'speed': 0,
            'eta': 0,
            'total_bytes': 0,
            'downloaded_bytes': 0,
            'error': None
        }
        
        # Create temporary directory for downloads
        temp_dir = tempfile.mkdtemp()
        
        # Configure download options with enhanced settings
        # Check if format needs audio merging
        download_opts = {
            'format': format_id,
            'outtmpl': os.path.join(temp_dir, '%(title)s.%(ext)s'),
            'quiet': True,
            'no_warnings': True,
            'no_check_certificate': True,
            'socket_timeout': 10,
            'retries': 1,
            'fragment_retries': 1,
            'buffersize': 1024,
            'merge_output_format': 'mp4',
            'keep_video': False,
            'postprocessors': [{
                'key': 'FFmpegVideoConvertor',
                'preferedformat': 'mp4',
            }],
            'progress_hooks': [progress_hook]
        }
        if ffmpeg_path:
            download_opts['ffmpeg_location'] = ffmpeg_path
        
        try:
            with yt_dlp.YoutubeDL(download_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                filename = ydl.prepare_filename(info)
                
                response = send_file(
                    filename,
                    as_attachment=True,
                    download_name=f"{info.get('title', 'video')}.{info.get('ext', 'mp4')}",
                    mimetype='video/mp4'
                )
                response.call_on_close(lambda: shutil.rmtree(temp_dir, ignore_errors=True))
                return response
        except Exception as download_error:
            # Try with fallback options optimized for performance
            fallback_opts = {
                'format': format_id,
                'outtmpl': os.path.join(temp_dir, '%(title)s.%(ext)s'),
                'quiet': True,
                'no_warnings': True,
                'no_check_certificate': True,
                'socket_timeout': 10,
                'retries': 1,
                'fragment_retries': 1,
                'buffersize': 1024,
                'merge_output_format': 'mp4',
                'keep_video': False,
                'postprocessors': [{
                    'key': 'FFmpegVideoConvertor',
                    'preferedformat': 'mp4',
                }],
                'progress_hooks': [progress_hook]
            }
            if ffmpeg_path:
                fallback_opts['ffmpeg_location'] = ffmpeg_path
            with yt_dlp.YoutubeDL(fallback_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                filename = ydl.prepare_filename(info)
                
                response = send_file(
                    filename,
                    as_attachment=True,
                    download_name=f"{info.get('title', 'video')}.{info.get('ext', 'mp4')}",
                    mimetype='video/mp4'
                )
                response.call_on_close(lambda: shutil.rmtree(temp_dir, ignore_errors=True))
                return response
            
    except yt_dlp.DownloadError as e:
        return jsonify({'error': format_download_error(e, 'download')}), 500
    except Exception as e:
        return jsonify({'error': f'Download failed: {str(e)}'}), 500

@app.route('/')
def index():
    """Serve the main HTML page"""
    return send_file(resource_path(os.path.join('static', 'index.html')))

if __name__ == '__main__':
    app.run(debug=True, host='127.0.0.1', port=5000)
