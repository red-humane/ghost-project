# app.py
from flask import Flask, render_template, request, jsonify, send_file
from flask_cors import CORS
import os
import re
import subprocess
import sys
from datetime import datetime
import yt_dlp
from pytubefix import YouTube
import threading
import time

def cleanup_old_files():
    """Cleanup files older than 1 hour"""
    while True:
        try:
            for filename in os.listdir('downloads'):
                filepath = os.path.join('downloads', filename)
                if os.path.getmtime(filepath) < time.time() - 3600:  # 1 hour
                    os.remove(filepath)
        except:
            pass
        time.sleep(300)  # Check every 5 minutes
        

app = Flask(__name__, static_folder='static', template_folder='templates')
CORS(app)

# Create necessary directories
os.makedirs('downloads', exist_ok=True)
os.makedirs('static', exist_ok=True)
os.makedirs('templates', exist_ok=True)

# ========== Video Download Functions (using yt-dlp) ==========

def check_ffmpeg():
    """Check if FFmpeg is installed and accessible."""
    try:
        subprocess.run(['ffmpeg', '-version'], capture_output=True, check=True)
        return True
    except (FileNotFoundError, subprocess.CalledProcessError):
        return False

def format_size(bytes_size):
    """Convert bytes to human readable format."""
    if not bytes_size:
        return "Unknown"
    
    for unit in ['B', 'KB', 'MB', 'GB']:
        if bytes_size < 1024:
            return f"{bytes_size:.2f} {unit}"
        bytes_size /= 1024
    return f"{bytes_size:.2f} GB"

def progress_hook(d):
    """Display download progress with detailed information."""
    if d['status'] == 'downloading':
        downloaded = d.get('downloaded_bytes', 0)
        total = d.get('total_bytes', 0) or d.get('total_bytes_estimate', 0)
        
        if total:
            percentage = (downloaded / total) * 100
            speed = d.get('speed', 0)
            speed_str = format_size(speed) + '/s' if speed else 'N/A'
            
            eta = d.get('eta', None)
            eta_str = str(datetime.fromtimestamp(eta).strftime('%M:%S')) if eta else 'N/A'
            
            progress = f"\rProgress: {percentage:.1f}% | Speed: {speed_str} | ETA: {eta_str}"
            sys.stdout.write(progress)
            sys.stdout.flush()

def get_best_format(formats, target_height, ffmpeg_available):
    """Select the best video format based on desired quality and FFmpeg availability."""
    if ffmpeg_available:
        return f'bestvideo[height<={target_height}][ext=mp4]+bestaudio[ext=m4a]/best[height<={target_height}][ext=mp4]/best'
    else:
        return f'best[height<={target_height}][ext=mp4]/best[ext=mp4]/best'

def download_video_ydl(url, quality=None):
    """Download YouTube video using yt-dlp with selected quality."""
    try:
        ffmpeg_available = check_ffmpeg()
        
        # Get video info first to ensure URL is valid
        ydl_opts_info = {
            'quiet': True,
            'no_warnings': True,
        }
        
        with yt_dlp.YoutubeDL(ydl_opts_info) as ydl:
            info = ydl.extract_info(url, download=False)
        
        title = info.get('title', 'Unknown Title')
        sanitized_title = sanitize_filename(title)
        
        # Get available formats
        formats = info.get('formats', [])
        quality_set = set()
        
        # Collect available qualities
        for f in formats:
            height = f.get('height')
            # If FFmpeg isn't available, only include formats that have both video and audio
            if height and (ffmpeg_available or f.get('acodec') != 'none'):
                quality_set.add(f"{height}p")
        
        # Sort qualities from lowest to highest
        quality_list = sorted(quality_set, key=lambda x: int(x.replace('p', '')))
        
        # If no quality specified, show available options and return them
        if not quality:
            return {
                'success': True,
                'title': title,
                'available_qualities': quality_list,
                'needs_quality_selection': True,
                'thumbnail': info.get('thumbnail', ''),
                'duration': info.get('duration', 0),
                'uploader': info.get('uploader', ''),
                'ffmpeg_available': ffmpeg_available
            }
        
        # Extract height from quality string (e.g., "720p" -> 720)
        height = int(re.search(r'(\d+)', quality).group(1)) if re.search(r'(\d+)', quality) else 720
        
        # Set format based on selected quality and FFmpeg availability
        format_str = get_best_format(formats, height, ffmpeg_available)
        
        # Configure download options
        filename = f"{sanitized_title}_{quality}.mp4"
        filepath = os.path.join('downloads', filename)
        
        # Check for existing files
        counter = 1
        while os.path.exists(filepath):
            filename = f"{sanitized_title}_{quality}_{counter}.mp4"
            filepath = os.path.join('downloads', filename)
            counter += 1
        
        ydl_opts = {
            'format': format_str,
            'outtmpl': os.path.join('downloads', f"{sanitized_title}.%(ext)s"),
            'quiet': True,
            'no_warnings': True,
            'merge_output_format': 'mp4',
            'progress_hooks': [progress_hook]
        }
        
        # Download the video
        print(f"\nDownloading video in {quality}...")
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])
        
        # Find the downloaded file
        actual_files = []
        for root, dirs, files in os.walk('downloads'):
            for file in files:
                if sanitized_title in file and file.endswith('.mp4'):
                    actual_files.append(os.path.join(root, file))
        
        if actual_files:
            actual_files.sort(key=os.path.getmtime, reverse=True)
            actual_file = actual_files[0]
            actual_filename = os.path.basename(actual_file)
            
            return {
                'success': True,
                'filename': actual_filename,
                'filepath': actual_file,
                'title': title,
                'quality': quality
            }
        else:
            return {
                'success': False,
                'error': 'File not found after download'
            }
            
    except Exception as e:
        return {
            'success': False,
            'error': str(e)
        }

# ========== Audio Download Functions (using pytubefix) ==========

def is_youtube_url(url):
    """Check if URL is from YouTube"""
    return 'youtube.com' in url.lower() or 'youtu.be' in url.lower()

def sanitize_filename(filename):
    """Remove invalid characters from filename"""
    filename = re.sub(r'[<>:"/\\|?*]', '', filename)
    filename = re.sub(r'[^\x00-\x7F]+', '', filename)
    if len(filename) > 200:
        filename = filename[:200]
    return filename.strip()

def get_audio_formats_pytube(url):
    """Get available audio formats using pytubefix."""
    try:
        yt = YouTube(url)
        
        # Get audio streams
        audio_streams = []
        for stream in yt.streams.filter(only_audio=True):
            try:
                filesize = stream.filesize if hasattr(stream, 'filesize') else 0
                audio_streams.append({
                    'format_id': str(stream.itag),
                    'abr': stream.abr if hasattr(stream, 'abr') else '128kbps',
                    'filesize': filesize,
                    'filesize_formatted': format_size(filesize),
                    'type': 'audio',
                    'format_note': f'{stream.abr if hasattr(stream, "abr") else "128kbps"}'
                })
            except:
                continue
        
        # Sort audio streams by bitrate (highest first)
        audio_streams.sort(key=lambda x: (
            -int(x['abr'].replace('kbps', '')) if 'kbps' in x['abr'] else 0
        ))
        
        return {
            'success': True,
            'title': yt.title,
            'thumbnail': yt.thumbnail_url,
            'duration': yt.length,
            'uploader': yt.author,
            'formats': audio_streams,
        }
    except Exception as e:
        return {
            'success': False,
            'error': str(e)
        }

def download_audio_pytube(url):
    """Download YouTube audio in highest quality using pytubefix."""
    try:
        yt = YouTube(url)
        title = yt.title
        sanitized_title = sanitize_filename(title)
        
        # Get highest quality audio stream
        audio_stream = yt.streams.filter(only_audio=True).order_by('abr').desc().first()
        if audio_stream is None:
            # Fallback to any audio stream
            audio_stream = yt.streams.get_audio_only()
        
        if audio_stream is None:
            return {'success': False, 'error': 'No audio stream found'}
        
        # Get quality info
        quality = audio_stream.abr if hasattr(audio_stream, 'abr') else 'Best'
        
        filename = f"{sanitized_title}_{quality}.mp3"
        filepath = os.path.join('downloads', filename)
        
        # Check for existing files
        counter = 1
        while os.path.exists(filepath):
            filename = f"{sanitized_title}_{quality}_{counter}.mp3"
            filepath = os.path.join('downloads', filename)
            counter += 1
        
        # Download
        audio_stream.download(output_path='downloads', filename=filename)
        
        return {
            'success': True,
            'filename': filename,
            'filepath': filepath,
            'title': title,
            'quality': quality
        }
    except Exception as e:
        return {
            'success': False,
            'error': str(e)
        }

# ========== HTML Template (Updated with quality selection flow) ==========
HTML_TEMPLATE = r'''<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Ghost Project | humane.</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Space+Mono:ital,wght@0,400;0,700;1,400&display=swap');

        :root {
            --bg-color: #000000;
            --text-color: #e0e0e0;
            --accent-red: #ff3b3b;
            --orb-glow: rgba(255, 255, 255, 0.05);
            --arc-color: rgba(255, 255, 255, 0.3);
        }

        body {
            background-color: var(--bg-color);
            color: var(--text-color);
            font-family: 'Space Mono', monospace;
            overflow: hidden;
            margin: 0;
            height: 100vh;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
        }

        /* --- UI Elements --- */
        .brand-logo {
            letter-spacing: -1px;
            font-weight: 700;
            opacity: 0.8;
            transition: opacity 0.3s;
        }
        
        .red-dot {
            color: var(--accent-red);
        }

        .ghost-title {
            text-transform: uppercase;
            letter-spacing: 0.8em;
            font-size: 0.75rem;
            color: rgba(255, 255, 255, 0.5);
            margin-bottom: 0.5rem;
            text-align: center;
            width: 100%;
            text-shadow: 0 0 10px rgba(255, 255, 255, 0.1);
        }

        /* Input Styling */
        .input-wrapper {
            position: relative;
            z-index: 20;
            width: 100%;
            max-width: 500px;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            gap: 0.8rem;
        }

        .agent-input {
            width: 100%;
            background: rgba(10, 10, 10, 0.4);
            border: 1px solid rgba(255, 255, 255, 0.15);
            color: white;
            padding: 1rem 2rem;
            font-size: 1rem;
            font-family: 'Space Mono', monospace;
            border-radius: 9999px;
            outline: none;
            backdrop-filter: blur(12px);
            text-align: center;
            transition: all 0.4s cubic-bezier(0.16, 1, 0.3, 1);
            box-shadow: 0 4px 30px rgba(0, 0, 0, 0.5);
        }

        .agent-input:focus {
            border-color: rgba(255, 255, 255, 0.5);
            background: rgba(20, 20, 20, 0.7);
            box-shadow: 0 0 25px rgba(255, 255, 255, 0.1), inset 0 0 10px rgba(255,255,255,0.05);
            transform: scale(1.02);
            letter-spacing: 0.05em;
        }

        .agent-input::placeholder {
            color: rgba(255, 255, 255, 0.2);
            transition: opacity 0.3s ease;
        }
        
        .agent-input:focus::placeholder {
            opacity: 0.5;
        }

        /* Button Styles */
        .button-group {
            display: flex;
            gap: 0.8rem;
            justify-content: center;
            flex-wrap: wrap;
            width: 100%;
        }

        .action-btn {
            background: rgba(255, 255, 255, 0.03);
            border: 1px solid rgba(255, 255, 255, 0.1);
            color: rgba(255, 255, 255, 0.5);
            padding: 0.6rem 1.2rem;
            font-family: 'Space Mono', monospace;
            font-size: 0.7rem;
            border-radius: 9999px;
            cursor: pointer;
            transition: all 0.3s cubic-bezier(0.2, 0.8, 0.2, 1);
            text-transform: uppercase;
            letter-spacing: 0.05em;
            backdrop-filter: blur(4px);
        }

        .action-btn:hover {
            background: rgba(255, 255, 255, 0.1);
            border-color: rgba(255, 255, 255, 0.4);
            color: #fff;
            transform: translateY(-2px);
            box-shadow: 0 5px 15px rgba(0,0,0,0.3);
        }

        .action-btn:active {
            transform: translateY(0);
        }

        .action-btn.loading {
            opacity: 0.7;
            cursor: not-allowed;
        }

        .action-btn.primary {
            background: rgba(255, 59, 59, 0.15);
            border-color: rgba(255, 59, 59, 0.3);
            color: #fff;
        }

        .action-btn.primary:hover {
            background: rgba(255, 59, 59, 0.25);
            border-color: rgba(255, 59, 59, 0.5);
        }

        .status-message {
            font-size: 0.8rem;
            color: rgba(255, 255, 255, 0.6);
            text-align: center;
            min-height: 1.5rem;
            margin-top: 0.5rem;
        }

        /* Quality Badge */
        .quality-badge {
            font-size: 0.6rem;
            color: rgba(255, 255, 255, 0.3);
            margin-top: 0.2rem;
            text-transform: uppercase;
            letter-spacing: 0.1em;
        }

        /* Quality Selection Step */
        .quality-selection {
            display: none;
            text-align: center;
            width: 100%;
            margin-top: 0.5rem;
            animation: fadeIn 0.5s ease;
        }

        .quality-selection.show {
            display: block;
        }

        .quality-options {
            display: flex;
            flex-direction: column;
            gap: 0.5rem;
            margin: 1rem 0;
            max-height: 200px;
            overflow-y: auto;
            padding: 0.5rem;
        }

        .quality-option {
            background: rgba(255, 255, 255, 0.03);
            border: 1px solid rgba(255, 255, 255, 0.1);
            color: rgba(255, 255, 255, 0.6);
            padding: 0.8rem;
            border-radius: 8px;
            cursor: pointer;
            text-align: center;
            font-size: 0.8rem;
            transition: all 0.2s ease;
        }

        .quality-option:hover {
            background: rgba(255, 255, 255, 0.1);
            border-color: rgba(255, 255, 255, 0.3);
            color: #fff;
            transform: translateY(-2px);
        }

        .quality-option.selected {
            background: rgba(255, 59, 59, 0.2);
            border-color: rgba(255, 59, 59, 0.5);
            color: #fff;
        }

        .quality-option .size {
            font-size: 0.7rem;
            color: rgba(255, 255, 255, 0.4);
            margin-top: 0.3rem;
        }

        /* Download Action Button */
        .download-action {
            display: none;
            text-align: center;
            width: 100%;
            margin-top: 0.5rem;
            animation: fadeIn 0.5s ease;
        }

        .download-action.show {
            display: block;
        }

        .download-btn-main {
            background: rgba(255, 59, 59, 0.2);
            border: 1px solid rgba(255, 59, 59, 0.4);
            color: #fff;
            padding: 0.8rem 2rem;
            font-family: 'Space Mono', monospace;
            font-size: 0.8rem;
            border-radius: 9999px;
            cursor: pointer;
            transition: all 0.3s ease;
            text-transform: uppercase;
            letter-spacing: 0.1em;
            width: 100%;
            max-width: 300px;
            margin: 0 auto;
        }

        .download-btn-main:hover {
            background: rgba(255, 59, 59, 0.3);
            border-color: rgba(255, 59, 59, 0.6);
            transform: translateY(-2px);
            box-shadow: 0 5px 15px rgba(255, 59, 59, 0.2);
        }

        .download-btn-main:disabled {
            opacity: 0.5;
            cursor: not-allowed;
            transform: none;
        }

        .download-btn-main .quality-info {
            font-size: 0.7rem;
            opacity: 0.8;
            margin-top: 0.3rem;
            letter-spacing: 0.05em;
        }

        /* Back Button */
        .back-btn {
            background: rgba(255, 255, 255, 0.03);
            border: 1px solid rgba(255, 255, 255, 0.1);
            color: rgba(255, 255, 255, 0.5);
            padding: 0.5rem 1rem;
            font-family: 'Space Mono', monospace;
            font-size: 0.7rem;
            border-radius: 9999px;
            cursor: pointer;
            transition: all 0.3s ease;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            margin-top: 1rem;
        }

        .back-btn:hover {
            background: rgba(255, 255, 255, 0.1);
            border-color: rgba(255, 255, 255, 0.3);
            color: #fff;
        }

        /* --- THE AI ORB ANIMATION --- */
        .scene-container {
            position: absolute;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            display: flex;
            align-items: center;
            justify-content: center;
            z-index: 0;
            pointer-events: none;
        }

        .orb-structure {
            position: relative;
            width: 400px;
            height: 400px;
            transform-style: preserve-3d;
            perspective: 1000px;
        }

        /* The central black void */
        .core-void {
            position: absolute;
            top: 50%;
            left: 50%;
            width: 180px;
            height: 180px;
            transform: translate(-50%, -50%);
            background: #000;
            border-radius: 50%;
            box-shadow: 0 0 60px 20px rgba(0,0,0,1), inset 0 0 40px rgba(0,0,0,1);
            z-index: 10;
        }

        /* The Arcs */
        .arc {
            position: absolute;
            top: 50%;
            left: 50%;
            border-radius: 50%;
            border: 1px solid transparent;
            transform-style: preserve-3d;
            box-sizing: border-box;
            will-change: transform;
        }

        .arc-1 {
            width: 220px;
            height: 220px;
            border-top: 1px solid rgba(255,255,255,0.3);
            border-bottom: 1px solid rgba(255,255,255,0.1);
            transform: translate(-50%, -50%) rotateX(60deg) rotateY(0deg);
            animation: spin-1 10s linear infinite;
        }

        .arc-2 {
            width: 260px;
            height: 260px;
            border-left: 1px solid rgba(255,255,255,0.2);
            border-right: 1px solid rgba(255, 255, 255, 0.2);
            transform: translate(-50%, -50%) rotateX(45deg) rotateY(45deg);
            animation: spin-2 15s linear infinite;
        }

        .arc-3 {
            width: 300px;
            height: 300px;
            border-top: 2px dashed rgba(255,255,255,0.15);
            border-bottom: 2px dashed rgba(255,255,255,0.15);
            transform: translate(-50%, -50%) rotateX(-30deg);
            animation: spin-3 20s linear infinite reverse;
        }

        .arc-4 {
            width: 350px;
            height: 350px;
            border: 1px solid rgba(255,255,255,0.05);
            transform: translate(-50%, -50%);
            animation: pulse-scale 4s ease-in-out infinite;
        }

        /* Background Particle Canvas */
        #particle-canvas {
            position: absolute;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            z-index: -1;
            opacity: 0.4;
        }

        /* Animations */
        @keyframes spin-1 {
            0% { transform: translate(-50%, -50%) rotateX(60deg) rotateZ(0deg); }
            100% { transform: translate(-50%, -50%) rotateX(60deg) rotateZ(360deg); }
        }

        @keyframes spin-2 {
            0% { transform: translate(-50%, -50%) rotateY(45deg) rotateZ(0deg); }
            100% { transform: translate(-50%, -50%) rotateY(45deg) rotateZ(-360deg); }
        }

        @keyframes spin-3 {
            0% { transform: translate(-50%, -50%) rotateX(-30deg) rotateY(0deg); }
            100% { transform: translate(-50%, -50%) rotateX(-30deg) rotateY(360deg); }
        }

        @keyframes pulse-scale {
            0%, 100% { transform: translate(-50%, -50%) scale(1); opacity: 0.5; }
            50% { transform: translate(-50%, -50%) scale(1.05); opacity: 0.8; }
        }

        @keyframes fadeIn {
            from { opacity: 0; }
            to { opacity: 1; }
        }
    </style>
</head>
<body class="antialiased selection:bg-white selection:text-black">

    <!-- Canvas for subtle background stars/data -->
    <canvas id="particle-canvas"></canvas>

    <!-- Header -->
    <header class="relative z-10 w-full p-8 flex justify-between items-start">
        <div class="brand-logo text-xl tracking-tighter">
            humane<span class="red-dot text-2xl leading-none">.</span>
        </div>
        <div class="text-xs text-neutral-600 font-bold tracking-widest">V 1.0.4</div>
    </header>

    <!-- Main Content & The Orb -->
    <main class="relative z-10 flex-grow flex flex-col justify-center items-center w-full px-4">
        
        <!-- The AI Representation (Background relative to input) -->
        <div class="scene-container">
            <div class="orb-structure" id="orb">
                <!-- Core Void (The Black "Planet") -->
                <div class="core-void"></div>
                
                <!-- Rotating Arcs -->
                <div class="arc arc-1"></div>
                <div class="arc arc-2"></div>
                <div class="arc arc-3"></div>
                <div class="arc arc-4"></div>
            </div>
        </div>

        <!-- Foreground Interface -->
        <div class="input-wrapper">
            <div class="ghost-title">Ghost Project</div>
            <input 
                type="text" 
                id="userInput"
                class="agent-input" 
                placeholder="Paste YouTube URL here..." 
                autocomplete="off"
                spellcheck="false"
            >
            <!-- Status Message -->
            <div class="status-message" id="statusMessage"></div>
            
            <!-- Actions -->
            <div class="button-group" id="actionButtons">
                <button class="action-btn primary" id="downloadVideoBtn">
                    <div>Download Video</div>
                    <div class="quality-badge">Select Quality</div>
                </button>
                <button class="action-btn primary" id="downloadAudioBtn">
                    <div>Download Audio</div>
                    <div class="quality-badge">Highest Quality</div>
                </button>
            </div>

            <!-- Quality Selection Step -->
            <div class="quality-selection" id="qualitySelection">
                <div class="text-sm text-gray-400 mb-2">Select Video Quality:</div>
                <div class="quality-options" id="qualityOptions">
                    <!-- Quality options will be populated here -->
                </div>
                <button class="back-btn" id="backToMainBtn">Back</button>
            </div>

            <!-- Download Action Button -->
            <div class="download-action" id="downloadAction">
                <button class="download-btn-main" id="startDownloadBtn">
                    <div>DOWNLOAD NOW</div>
                    <div class="quality-info" id="downloadQualityInfo"></div>
                </button>
                <button class="back-btn" id="backToQualityBtn">Back to Quality Selection</button>
            </div>
        </div>
    </main>

    <!-- Footer -->
    <footer class="relative z-10 w-full p-6 text-center">
        <p class="text-[10px] text-neutral-700 uppercase tracking-[0.2em]">
            System Online &bull; Secure Connection
        </p>
    </footer>

    <script>
        // --- 1. Canvas Particle Background ---
        const canvas = document.getElementById('particle-canvas');
        const ctx = canvas.getContext('2d');
        
        let width, height;
        let particles = [];
        
        function resize() {
            width = canvas.width = window.innerWidth;
            height = canvas.height = window.innerHeight;
        }
        
        class Particle {
            constructor() {
                this.reset();
            }
            
            reset() {
                this.x = Math.random() * width;
                this.y = Math.random() * height;
                this.vx = (Math.random() - 0.5) * 0.5;
                this.vy = (Math.random() - 0.5) * 0.5;
                this.size = Math.random() * 1.5;
                this.alpha = Math.random() * 0.5;
            }
            
            update() {
                this.x += this.vx;
                this.y += this.vy;
                
                if (this.x < 0 || this.x > width) this.vx *= -1;
                if (this.y < 0 || this.y > height) this.vy *= -1;
            }
            
            draw() {
                ctx.fillStyle = `rgba(255, 255, 255, ${this.alpha})`;
                ctx.beginPath();
                ctx.arc(this.x, this.y, this.size, 0, Math.PI * 2);
                ctx.fill();
            }
        }
        
        function initParticles() {
            particles = [];
            for (let i = 0; i < 100; i++) {
                particles.push(new Particle());
            }
        }
        
        function animateParticles() {
            ctx.clearRect(0, 0, width, height);
            particles.forEach(p => {
                p.update();
                p.draw();
            });
            requestAnimationFrame(animateParticles);
        }
        
        window.addEventListener('resize', () => {
            resize();
            initParticles();
        });
        
        resize();
        initParticles();
        animateParticles();

        // --- 2. DOM Elements ---
        const userInput = document.getElementById('userInput');
        const statusMessage = document.getElementById('statusMessage');
        const downloadVideoBtn = document.getElementById('downloadVideoBtn');
        const downloadAudioBtn = document.getElementById('downloadAudioBtn');
        const actionButtons = document.getElementById('actionButtons');
        const qualitySelection = document.getElementById('qualitySelection');
        const qualityOptions = document.getElementById('qualityOptions');
        const backToMainBtn = document.getElementById('backToMainBtn');
        const downloadAction = document.getElementById('downloadAction');
        const startDownloadBtn = document.getElementById('startDownloadBtn');
        const downloadQualityInfo = document.getElementById('downloadQualityInfo');
        const backToQualityBtn = document.getElementById('backToQualityBtn');

        // State variables
        let currentUrl = '';
        let selectedQuality = null;
        let videoData = null;
        let isVideoDownload = true;

        // URL validation
        function isValidYouTubeURL(string) {
            return string.includes('youtube.com') || string.includes('youtu.be');
        }

        function updateStatus(message, isError = false, isSuccess = false) {
            statusMessage.textContent = message;
            if (isError) {
                statusMessage.style.color = '#ff3b3b';
            } else if (isSuccess) {
                statusMessage.style.color = '#4ade80';
            } else {
                statusMessage.style.color = 'rgba(255, 255, 255, 0.6)';
            }
        }

        function setLoading(btn, isLoading) {
            if (isLoading) {
                btn.classList.add('loading');
                btn.disabled = true;
            } else {
                btn.classList.remove('loading');
                btn.disabled = false;
            }
        }

        // Show quality selection step
        function showQualitySelection() {
            if (!videoData || !videoData.available_qualities) {
                updateStatus('Please paste a YouTube URL first', true);
                return;
            }

            // Hide action buttons, show quality selection
            actionButtons.style.display = 'none';
            qualitySelection.classList.add('show');
            
            // Render quality options
            qualityOptions.innerHTML = '';
            videoData.available_qualities.forEach((quality, index) => {
                const option = document.createElement('div');
                option.className = 'quality-option';
                option.innerHTML = `
                    <div>${quality}</div>
                `;
                
                option.addEventListener('click', () => {
                    // Remove selected class from all options
                    document.querySelectorAll('.quality-option').forEach(opt => {
                        opt.classList.remove('selected');
                    });
                    
                    // Add selected class to clicked option
                    option.classList.add('selected');
                    selectedQuality = quality;
                    
                    // Show download button
                    setTimeout(() => {
                        qualitySelection.classList.remove('show');
                        downloadAction.classList.add('show');
                        downloadQualityInfo.textContent = `Quality: ${quality}`;
                        updateStatus(`Ready to download in ${quality}`, false, true);
                    }, 300);
                });
                
                qualityOptions.appendChild(option);
            });
            
            updateStatus('Select your preferred video quality');
        }

        // Show main action buttons
        function showMainActions() {
            qualitySelection.classList.remove('show');
            downloadAction.classList.remove('show');
            actionButtons.style.display = 'flex';
            selectedQuality = null;
            updateStatus('Ready to download');
        }

        // Fetch video info and get available qualities
        async function fetchVideoQualities(url) {
            if (!url || !isValidYouTubeURL(url)) {
                updateStatus('Please enter a valid YouTube URL', true);
                return null;
            }

            updateStatus('Fetching video information...');
            setLoading(downloadVideoBtn, true);
            setLoading(downloadAudioBtn, true);

            try {
                const response = await fetch('/get_video_qualities', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                    },
                    body: JSON.stringify({ url: url })
                });
                
                const data = await response.json();
                
                if (data.success) {
                    if (data.needs_quality_selection) {
                        videoData = data;
                        updateStatus('✓ Select a quality below', false, true);
                        showQualitySelection();
                    } else {
                        updateStatus(`Error: ${data.error}`, true);
                    }
                    return data;
                } else {
                    updateStatus(`Error: ${data.error}`, true);
                    return null;
                }
            } catch (error) {
                updateStatus(`Network error: ${error.message}`, true);
                return null;
            } finally {
                setLoading(downloadVideoBtn, false);
                setLoading(downloadAudioBtn, false);
            }
        }

        // Start download
        async function startDownload() {
            if (!currentUrl || !selectedQuality) {
                updateStatus('Please select a quality first', true);
                return;
            }

            setLoading(startDownloadBtn, true);
            startDownloadBtn.innerHTML = '<div>DOWNLOADING...</div><div class="quality-info">Please wait</div>';
            
            try {
                const response = await fetch('/download_video', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                    },
                    body: JSON.stringify({
                        url: currentUrl,
                        quality: selectedQuality
                    })
                });
                
                const data = await response.json();
                
                if (data.success) {
                    updateStatus(`Downloading: ${data.title}`, false, true);
                    
                    // Create download link
                    const a = document.createElement('a');
                    a.href = `/download_file/${encodeURIComponent(data.filename)}`;
                    a.download = data.filename;
                    document.body.appendChild(a);
                    a.click();
                    document.body.removeChild(a);
                    
                    updateStatus(`✓ Download complete: ${data.title}`, false, true);
                    startDownloadBtn.innerHTML = '<div>DOWNLOAD COMPLETE!</div><div class="quality-info">✓</div>';
                    
                    // Reset after 3 seconds
                    setTimeout(() => {
                        startDownloadBtn.innerHTML = '<div>DOWNLOAD NOW</div><div class="quality-info" id="downloadQualityInfo"></div>';
                        setLoading(startDownloadBtn, false);
                        showMainActions();
                    }, 3000);
                } else {
                    updateStatus(`Error: ${data.error}`, true);
                    startDownloadBtn.innerHTML = '<div>DOWNLOAD NOW</div><div class="quality-info" id="downloadQualityInfo"></div>';
                    setLoading(startDownloadBtn, false);
                }
            } catch (error) {
                updateStatus(`Network error: ${error.message}`, true);
                startDownloadBtn.innerHTML = '<div>DOWNLOAD NOW</div><div class="quality-info" id="downloadQualityInfo"></div>';
                setLoading(startDownloadBtn, false);
            }
        }

        // Handle audio download
        async function handleAudioDownload() {
            if (!currentUrl || !isValidYouTubeURL(currentUrl)) {
                updateStatus('Please enter a valid YouTube URL first', true);
                return;
            }
            
            isVideoDownload = false;
            
            updateStatus('Preparing audio download...');
            setLoading(downloadAudioBtn, true);

            try {
                const response = await fetch('/download_audio', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                    },
                    body: JSON.stringify({ url: currentUrl })
                });
                
                const data = await response.json();
                
                if (data.success) {
                    updateStatus(`Downloading audio: ${data.title}`, false, true);
                    
                    // Create download link
                    const a = document.createElement('a');
                    a.href = `/download_file/${encodeURIComponent(data.filename)}`;
                    a.download = data.filename;
                    document.body.appendChild(a);
                    a.click();
                    document.body.removeChild(a);
                    
                    updateStatus(`✓ Audio download complete: ${data.title}`, false, true);
                } else {
                    updateStatus(`Error: ${data.error}`, true);
                }
            } catch (error) {
                updateStatus(`Network error: ${error.message}`, true);
            } finally {
                setLoading(downloadAudioBtn, false);
            }
        }

        // Event Listeners
        userInput.addEventListener('paste', (e) => {
            setTimeout(() => {
                const url = userInput.value.trim();
                if (url && isValidYouTubeURL(url)) {
                    currentUrl = url;
                    updateStatus('Press Enter or click Download Video');
                } else if (url) {
                    updateStatus('Please enter a valid YouTube URL', true);
                }
            }, 100);
        });

        userInput.addEventListener('input', () => {
            const url = userInput.value.trim();
            if (url !== currentUrl) {
                currentUrl = url;
                videoData = null;
                selectedQuality = null;
                showMainActions();
                
                if (url && isValidYouTubeURL(url)) {
                    updateStatus('Press Enter to analyze');
                } else if (url) {
                    updateStatus('Enter a YouTube URL');
                } else {
                    updateStatus('Paste a YouTube URL to begin');
                }
            }
        });

        userInput.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') {
                const url = userInput.value.trim();
                if (url && isValidYouTubeURL(url)) {
                    currentUrl = url;
                    updateStatus('Ready - click Download Video or Download Audio');
                }
            }
        });

        downloadVideoBtn.addEventListener('click', () => {
            if (!currentUrl || !isValidYouTubeURL(currentUrl)) {
                updateStatus('Please enter a valid YouTube URL first', true);
                return;
            }
            
            isVideoDownload = true;
            fetchVideoQualities(currentUrl);
        });

        downloadAudioBtn.addEventListener('click', handleAudioDownload);

        backToMainBtn.addEventListener('click', showMainActions);
        
        backToQualityBtn.addEventListener('click', () => {
            downloadAction.classList.remove('show');
            qualitySelection.classList.add('show');
            updateStatus('Select your preferred video quality');
        });

        startDownloadBtn.addEventListener('click', startDownload);

        // Initialize
        updateStatus('Paste a YouTube URL to begin');
    </script>
</body>
</html>'''

# Save HTML template with proper encoding
with open('templates/index.html', 'w', encoding='utf-8') as f:
    f.write(HTML_TEMPLATE)

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/get_video_qualities', methods=['POST'])
def get_video_qualities():
    """Get available video qualities for YouTube URL"""
    data = request.json
    url = data.get('url')
    
    if not url:
        return jsonify({'success': False, 'error': 'No URL provided'})
    
    if not is_youtube_url(url):
        return jsonify({
            'success': False, 
            'error': 'Please enter a valid YouTube URL'
        })
    
    try:
        # Call download_video_ydl without quality to get available options
        result = download_video_ydl(url, quality=None)
        return jsonify(result)
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        })

@app.route('/download_video', methods=['POST'])
def download_video_route():
    """Download YouTube video with selected quality using yt-dlp"""
    data = request.json
    url = data.get('url')
    quality = data.get('quality')
    
    if not url:
        return jsonify({'success': False, 'error': 'No URL provided'})
    
    if not is_youtube_url(url):
        return jsonify({
            'success': False, 
            'error': 'Please enter a valid YouTube URL'
        })
    
    try:
        result = download_video_ydl(url, quality)
        return jsonify(result)
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        })

@app.route('/download_audio', methods=['POST'])
def download_audio_route():
    """Download YouTube audio in highest quality using pytubefix"""
    data = request.json
    url = data.get('url')
    
    if not url:
        return jsonify({'success': False, 'error': 'No URL provided'})
    
    if not is_youtube_url(url):
        return jsonify({
            'success': False, 
            'error': 'Please enter a valid YouTube URL'
        })
    
    try:
        result = download_audio_pytube(url)
        return jsonify(result)
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        })

@app.route('/download_file/<filename>')
def download_file(filename):
    from urllib.parse import unquote
    filename = unquote(filename)
    filepath = os.path.join('downloads', filename)
    
    if os.path.exists(filepath):
        return send_file(filepath, as_attachment=True)
    
    # Try to find the file
    for actual_file in os.listdir('downloads'):
        if filename.split('.')[0] in actual_file:
            return send_file(os.path.join('downloads', actual_file), as_attachment=True)
    
    return jsonify({'success': False, 'error': 'File not found'}), 404

cleanup_thread = threading.Thread(target=cleanup_old_files, daemon=True)
cleanup_thread.start()

if __name__ == '__main__':
    print("🚀 Starting Ghost Project - YouTube Downloader")
    print(f"🌐 Server running at: http://localhost:5000")
    print(f"💾 Downloads folder: {os.path.abspath('downloads')}")
    print("\n🛑 Press Ctrl+C to stop\n")
    
    app.run(debug=True, port=5000)