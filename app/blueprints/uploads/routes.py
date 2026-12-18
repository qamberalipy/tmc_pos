from flask import redirect, request, jsonify, session
from . import uploads_bp
from .services import (
    start_multipart_upload,
    generate_part_urls,
    finish_multipart_upload,
    generate_presigned_download_url,
)
from app.security_audit import log_security_event


@uploads_bp.before_request
def require_authenticated_upload():
    """Require an active logged-in session for all upload and presign endpoints."""
    if 'user_id' not in session:
        log_security_event("unauthenticated_upload_attempt")
        return jsonify({"error": "authentication_required", "message": "Please sign in."}), 401

@uploads_bp.route('/api/upload/init', methods=['POST'])
def init_upload():
    """API Endpoint: Starts the upload session."""
    data = request.get_json()
    if not data:
        return jsonify({"error": "Invalid request. JSON payload missing."}), 400
        
    filename = data.get('filename')
    content_type = data.get('content_type')
    
    if not filename or not content_type:
        return jsonify({"error": "Missing required fields: 'filename' or 'content_type'"}), 400
        
    try:
        upload_id, file_key = start_multipart_upload(
            filename=filename, 
            content_type=content_type,
            target_folder=data.get('target_folder'),
            file_size_bytes=data.get('file_size_bytes'),
        )
        return jsonify({"upload_id": upload_id, "file_key": file_key}), 200
        
    except ValueError as ve:
        return jsonify({"error": str(ve)}), 400
    except Exception as e:
        print(f"[Uploads-API] Fatal Init Error: {str(e)}")
        return jsonify({"error": "Failed to initialize upload session."}), 500


@uploads_bp.route('/api/upload/chunk-urls', methods=['POST'])
def get_chunk_urls():
    """API Endpoint: Generates pre-signed URLs for precise chunks."""
    data = request.get_json()
    if not data:
        return jsonify({"error": "Invalid request. JSON payload missing."}), 400
        
    required_fields = ['file_key', 'upload_id']
    if any(f not in data for f in required_fields):
        return jsonify({"error": f"Missing required fields. Expected: {', '.join(required_fields)}"}), 400
        
    try:
        # THE FIX: Extract the specific partNumber requested by Uppy
        part_number = data.get('partNumber') 
        total_parts = data.get('total_parts')
        
        if part_number is not None:
            urls = generate_part_urls(
                file_key=str(data['file_key']), 
                upload_id=str(data['upload_id']), 
                part_number=int(part_number)
            )
        elif total_parts is not None:
            urls = generate_part_urls(
                file_key=str(data['file_key']), 
                upload_id=str(data['upload_id']), 
                total_parts=int(total_parts)
            )
        else:
            raise ValueError("Missing chunk identification parameters (partNumber or total_parts).")
            
        return jsonify({"urls": urls}), 200
        
    except ValueError as ve:
        return jsonify({"error": str(ve)}), 400
    except Exception as e:
        print(f"[Uploads-API] Fatal Chunk Error: {str(e)}")
        return jsonify({"error": "Failed to generate secure chunk endpoints."}), 500


@uploads_bp.route('/api/upload/complete', methods=['POST'])
def complete_upload():
    """API Endpoint: Assembles the chunks into the final file."""
    data = request.get_json()
    if not data:
        return jsonify({"error": "Invalid request. JSON payload missing."}), 400
        
    required_fields = ['file_key', 'upload_id', 'parts']
    if any(f not in data for f in required_fields):
        return jsonify({"error": f"Missing required fields. Expected: {', '.join(required_fields)}"}), 400
        
    try:
        final_url = finish_multipart_upload(
            file_key=str(data['file_key']), 
            upload_id=str(data['upload_id']), 
            parts=data['parts'] 
        )
        return jsonify({"message": "Upload assembled successfully", "file_url": final_url}), 200
        
    except ValueError as ve:
        return jsonify({"error": str(ve)}), 400
    except Exception as e:
        print(f"[Uploads-API] Fatal Assembly Error: {str(e)}")
        return jsonify({"error": "Failed to finalize file assembly on storage server."}), 500


@uploads_bp.route('/api/file/presign', methods=['GET'])
def get_presigned_file_url():
    """Return a short-lived (10m) presigned R2 URL for an authenticated user."""
    target = request.args.get('key') or request.args.get('url')
    filename = request.args.get('filename')
    if not target:
        return jsonify({"error": "Missing required parameter: 'key' or 'url'."}), 400
    try:
        signed_url = generate_presigned_download_url(target, expires_in=600, filename=filename)
        return jsonify({"url": signed_url, "expires_in": 600}), 200
    except ValueError as ve:
        return jsonify({"error": str(ve)}), 400
    except Exception as e:
        print(f"[Uploads-API] Presign Download Error: {str(e)}")
        return jsonify({"error": "Failed to generate file access URL."}), 500


@uploads_bp.route('/api/file/download', methods=['GET'])
def download_file_redirect():
    """Redirect authenticated user to a presigned R2 URL with original Content-Disposition filename."""
    target = request.args.get('key') or request.args.get('url')
    filename = request.args.get('filename')
    if not target:
        return jsonify({"error": "Missing required parameter: 'key' or 'url'."}), 400
    try:
        signed_url = generate_presigned_download_url(target, expires_in=600, filename=filename)
        return redirect(signed_url, code=302)
    except ValueError as ve:
        return jsonify({"error": str(ve)}), 400
    except Exception as e:
        print(f"[Uploads-API] File Download Error: {str(e)}")
        return jsonify({"error": "Failed to generate file download URL."}), 500