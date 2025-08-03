from flask import Flask, request, send_from_directory, jsonify
from flask_socketio import SocketIO
from flask_cors import CORS
import os
import time
import threading
import logging

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app, origins="*")
socketio = SocketIO(app, cors_allowed_origins="*", logger=True, engineio_logger=True)

# Configuration
UPLOAD_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads")
MAX_FILE_AGE = 7 * 24 * 60 * 60  # 7 days in seconds
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB per file
ALLOWED_EXTENSIONS = {
    'txt', 'pdf', 'png', 'jpg', 'jpeg', 'gif', 'doc', 'docx', 
    'xls', 'xlsx', 'ppt', 'pptx', 'zip', 'rar', '7z', 'mp3', 
    'mp4', 'avi', 'mov', 'wav', 'py', 'js', 'html', 'css', 'json'
}

# Ensure upload folder exists
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

def allowed_file(filename):
    """Check if file extension is allowed"""
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def get_file_size_mb(file_path):
    """Get file size in MB"""
    return os.path.getsize(file_path) / (1024 * 1024)

@app.route("/")
def index():
    """Health check endpoint"""
    return jsonify({
        "status": "running",
        "message": "Viboura WebSocket Server",
        "upload_folder": UPLOAD_FOLDER,
        "max_file_age_days": MAX_FILE_AGE // (24 * 60 * 60),
        "allowed_extensions": list(ALLOWED_EXTENSIONS)
    })

@app.route("/health")
def health():
    """Detailed health check"""
    try:
        files_count = len(os.listdir(UPLOAD_FOLDER))
        total_size = sum(
            os.path.getsize(os.path.join(UPLOAD_FOLDER, f)) 
            for f in os.listdir(UPLOAD_FOLDER)
        ) / (1024 * 1024)  # Convert to MB
        
        return jsonify({
            "status": "healthy",
            "files_count": files_count,
            "total_size_mb": round(total_size, 2),
            "upload_folder": UPLOAD_FOLDER
        })
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500

# WebSocket Events
@socketio.on('connect')
def handle_connect():
    """Handle client connection"""
    logger.info(f"Client connected: {request.sid}")
    socketio.emit('message', {'type': 'info', 'text': 'Connected to server'})

@socketio.on('disconnect')
def handle_disconnect():
    """Handle client disconnection"""
    logger.info(f"Client disconnected: {request.sid}")

@socketio.on('text')
def handle_text(data):
    """Handle text sharing via WebSocket"""
    try:
        shared_text = data.get("text", "")
        logger.info(f"Received text from {request.sid}: {len(shared_text)} characters")
        
        # Broadcast to all connected clients
        socketio.emit("text", {"text": shared_text})
        
    except Exception as e:
        logger.error(f"Error handling text: {e}")
        socketio.emit('error', {'message': 'Failed to process text'})

# File Upload API
@app.route("/upload", methods=["POST"])
def upload_file():
    """Handle file uploads"""
    try:
        if "files" not in request.files:
            return jsonify({"error": "No file part in request"}), 400
        
        files = request.files.getlist("files")
        if not files or all(file.filename == '' for file in files):
            return jsonify({"error": "No files selected"}), 400

        uploaded_files = []
        errors = []

        for file in files:
            if file and file.filename:
                # Validate file extension
                if not allowed_file(file.filename):
                    errors.append(f"{file.filename}: File type not allowed")
                    continue

                # Create unique filename with timestamp
                timestamp = int(time.time())
                safe_filename = file.filename.replace(" ", "_")
                filename = f"{timestamp}_{safe_filename}"
                file_path = os.path.join(UPLOAD_FOLDER, filename)

                # Save file temporarily to check size
                file.save(file_path)
                
                # Check file size
                if get_file_size_mb(file_path) > MAX_FILE_SIZE / (1024 * 1024):
                    os.remove(file_path)  # Remove oversized file
                    errors.append(f"{file.filename}: File too large (max 50MB)")
                    continue

                uploaded_files.append(filename)
                logger.info(f"Uploaded file: {filename}")

        # Notify all clients to refresh file list
        if uploaded_files:
            socketio.emit("refresh")

        response_data = {
            "message": f"Successfully uploaded {len(uploaded_files)} file(s)",
            "uploaded_files": uploaded_files
        }
        
        if errors:
            response_data["errors"] = errors
            
        return jsonify(response_data), 200 if uploaded_files else 400

    except Exception as e:
        logger.error(f"Upload error: {e}")
        return jsonify({"error": "Upload failed", "details": str(e)}), 500

# List Files API
@app.route("/files", methods=["GET"])
def list_files():
    """List all uploaded files"""
    try:
        files = []
        for filename in os.listdir(UPLOAD_FOLDER):
            file_path = os.path.join(UPLOAD_FOLDER, filename)
            if os.path.isfile(file_path):
                # Get file info
                stat = os.stat(file_path)
                files.append({
                    "name": filename,
                    "size": stat.st_size,
                    "modified": stat.st_mtime,
                    "size_mb": round(stat.st_size / (1024 * 1024), 2)
                })
        
        # Sort by modification time (newest first)
        files.sort(key=lambda x: x['modified'], reverse=True)
        
        # Return just filenames for compatibility with frontend
        return jsonify([f["name"] for f in files])
        
    except Exception as e:
        logger.error(f"Error listing files: {e}")
        return jsonify({"error": "Failed to list files"}), 500

# File Download API
@app.route("/download/<filename>", methods=["GET"])
def download_file(filename):
    """Download a specific file"""
    try:
        file_path = os.path.join(UPLOAD_FOLDER, filename)
        if not os.path.exists(file_path):
            return jsonify({"error": "File not found"}), 404
            
        logger.info(f"Downloading file: {filename}")
        return send_from_directory(UPLOAD_FOLDER, filename, as_attachment=True)
        
    except Exception as e:
        logger.error(f"Download error: {e}")
        return jsonify({"error": "Download failed"}), 500

# Delete File API
@app.route("/delete/<filename>", methods=["DELETE"])
def delete_file(filename):
    """Delete a specific file"""
    try:
        file_path = os.path.join(UPLOAD_FOLDER, filename)
        if not os.path.exists(file_path):
            return jsonify({"error": "File not found"}), 404
        
        os.remove(file_path)
        logger.info(f"Deleted file: {filename}")
        
        # Notify all clients to refresh file list
        socketio.emit("refresh")
        
        return jsonify({"message": "File deleted successfully"}), 200
        
    except Exception as e:
        logger.error(f"Delete error: {e}")
        return jsonify({"error": "Failed to delete file"}), 500

# Background cleanup task
def cleanup_old_files():
    """Background task to clean up old files"""
    while True:
        try:
            current_time = time.time()
            deleted_count = 0
            
            for filename in os.listdir(UPLOAD_FOLDER):
                file_path = os.path.join(UPLOAD_FOLDER, filename)
                try:
                    # Extract timestamp from filename
                    if '_' in filename:
                        timestamp_str = filename.split("_")[0]
                        file_timestamp = int(timestamp_str)
                        
                        if current_time - file_timestamp > MAX_FILE_AGE:
                            os.remove(file_path)
                            deleted_count += 1
                            logger.info(f"Auto-deleted old file: {filename}")
                            
                except (ValueError, IndexError):
                    # Skip files that don't follow the timestamp format
                    continue
                    
            if deleted_count > 0:
                logger.info(f"Cleanup completed: {deleted_count} old files deleted")
                socketio.emit("refresh")  # Notify clients
                
        except Exception as e:
            logger.error(f"Cleanup error: {e}")
            
        # Sleep for 24 hours
        time.sleep(24 * 60 * 60)

# Error handlers
@app.errorhandler(404)
def not_found(error):
    return jsonify({"error": "Endpoint not found"}), 404

@app.errorhandler(500)
def internal_error(error):
    return jsonify({"error": "Internal server error"}), 500

@app.errorhandler(413)
def too_large(error):
    return jsonify({"error": "File too large"}), 413

# Start cleanup thread
cleanup_thread = threading.Thread(target=cleanup_old_files, daemon=True)
cleanup_thread.start()

if __name__ == "__main__":
    logger.info("Starting Viboura server...")
    logger.info(f"Upload folder: {UPLOAD_FOLDER}")
    logger.info(f"Max file age: {MAX_FILE_AGE // (24 * 60 * 60)} days")
    logger.info(f"Max file size: {MAX_FILE_SIZE // (1024 * 1024)} MB")
    
    socketio.run(
        app, 
        host="0.0.0.0", 
        port=int(os.environ.get("PORT", 5000)),
        debug=False,
        allow_unsafe_werkzeug=True
    )