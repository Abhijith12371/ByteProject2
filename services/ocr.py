import os
import io
import pdfplumber
from PIL import Image
from typing import List
from fastapi import UploadFile

# Google Vision is optional — only needed for handwritten papers
try:
    from google.cloud import vision as gvision
    cred_path = os.getenv("GOOGLE_VISION_CREDENTIALS", "")
    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = cred_path
    # Only enable Google Vision if the path is not empty AND the file exists
    VISION_AVAILABLE = bool(cred_path) and os.path.exists(cred_path)
except ImportError:
    VISION_AVAILABLE = False


def extract_from_pdf(file_bytes: bytes) -> str:
    """
    Extract text from a typed/digital PDF.
    Uses pdfplumber — free, no API needed, works perfectly for typed sheets.
    """
    text_parts = []
    try:
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
            for i, page in enumerate(pdf.pages):
                text = page.extract_text()
                if text and text.strip():
                    text_parts.append(f"[Page {i+1}]\n{text.strip()}")
        return "\n\n".join(text_parts) if text_parts else None
    except Exception as e:
        raise ValueError(f"PDF extraction failed: {str(e)}")


def extract_from_image_google(file_bytes: bytes) -> str:
    """
    Extract text from a scanned/handwritten image using Google Cloud Vision.
    Only used when GOOGLE_VISION_CREDENTIALS is set in .env
    """
    if not VISION_AVAILABLE:
        raise ValueError(
            "Google Vision not configured. "
            "Set GOOGLE_VISION_CREDENTIALS in .env for handwritten paper support. "
            "For typed PDFs, use extract_from_pdf instead."
        )
    client = gvision.ImageAnnotatorClient()
    image = gvision.Image(content=file_bytes)
    response = client.document_text_detection(image=image)

    if response.error.message:
        raise ValueError(f"Google Vision error: {response.error.message}")

    return response.full_text_annotation.text


def extract_from_image_pillow(file_bytes: bytes) -> str:
    """
    Basic image-to-text using Pillow (very limited — mainly for clean printed images).
    Fallback when Google Vision is not available.
    """
    try:
        import pytesseract
        import shutil
        from PIL import ImageEnhance, ImageFilter
        
        # On Windows, pytesseract needs the explicit path to the tesseract executable if it's not in PATH.
        if os.name == 'nt' and not shutil.which("tesseract"):
            pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'
            
        img = Image.open(io.BytesIO(file_bytes))
        
        # --- Preprocessing to assist Handwritten OCR ---
        img = img.convert('L')  # Convert to Grayscale
        # 2x upscale
        img = img.resize((img.width * 2, img.height * 2), Image.Resampling.LANCZOS)
        # Increase Contrast
        enhancer = ImageEnhance.Contrast(img)
        img = enhancer.enhance(2.0)
        # Sharpen
        img = img.filter(ImageFilter.SHARPEN)
        
        # Force pytesseract to assume a block of text (--psm 6) or sparse text (--psm 11)
        # For general papers, --psm 3 is default, but --psm 6 often does better on handwritten crop
        return pytesseract.image_to_string(img, config='--psm 3')
    except Exception as e:
        raise ValueError(
            f"Tesseract failed: {str(e)}\n\n"
            "If you see 'tesseract is not installed', you must download and install Tesseract-OCR for Windows from:\n"
            "https://github.com/UB-Mannheim/tesseract/wiki\n\n"
            "Once installed at C:\\Program Files\\Tesseract-OCR, the backend will detect it automatically!"
        )


def extract_text(file_bytes: bytes, filename: str) -> str:
    """
    Main entry point — auto-detects file type and extracts text.

    For typed PDFs   → pdfplumber (free, instant)
    For scanned PDFs → Google Vision if configured, else error
    For images       → Google Vision if configured, else pytesseract
    """
    filename_lower = filename.lower()

    # --- PDF ---
    if filename_lower.endswith(".pdf"):
        text = extract_from_pdf(file_bytes)

        # If pdfplumber returned nothing, it's a scanned PDF
        if not text or len(text.strip()) < 20:
            if VISION_AVAILABLE:
                # Convert first page of scanned PDF to image, then OCR
                return _ocr_scanned_pdf(file_bytes)
            else:
                raise ValueError(
                    "This PDF appears to be scanned/handwritten. "
                    "Text extraction requires Google Vision. "
                    "Please configure GOOGLE_VISION_CREDENTIALS in .env, "
                    "or upload a typed PDF."
                )
        return text

    # --- Image files ---
    elif filename_lower.endswith((".jpg", ".jpeg", ".png", ".webp")):
        if VISION_AVAILABLE:
            return extract_from_image_google(file_bytes)
        else:
            return extract_from_image_pillow(file_bytes)

    else:
        raise ValueError(
            f"Unsupported file type: {filename}. "
            "Supported: PDF, JPG, JPEG, PNG, WEBP"
        )


def _ocr_scanned_pdf(file_bytes: bytes) -> str:
    """Convert scanned PDF pages to images and OCR them via Google Vision."""
    try:
        from pdf2image import convert_from_bytes
        pages = convert_from_bytes(file_bytes)
        results = []
        for i, page in enumerate(pages):
            buf = io.BytesIO()
            page.save(buf, format="PNG")
            text = extract_from_image_google(buf.getvalue())
            results.append(f"[Page {i+1}]\n{text}")
        return "\n\n".join(results)
    except ImportError:
        raise ValueError(
            "pdf2image not installed. Run: pip install pdf2image "
            "Also requires poppler: sudo apt install poppler-utils"
        )


# ── Multi-file extraction function ──
async def extract_text_from_multiple_files(files: List[UploadFile]) -> str:
    """
    Extract text from multiple uploaded files (PDFs or images).
    Combines text from all files in order.
    """
    all_text_parts = []
    
    for idx, file in enumerate(files):
        try:
            file_bytes = await file.read()
            filename = file.filename
            
            # Extract text from each file
            text = extract_text(file_bytes, filename)
            
            if text and text.strip():
                all_text_parts.append(f"=== Document {idx + 1}: {filename} ===\n{text}")
            else:
                print(f"Warning: No text extracted from {filename}")
                
        except Exception as e:
            raise ValueError(f"Error processing {file.filename}: {str(e)}")
    
    if not all_text_parts:
        raise ValueError("No text could be extracted from any of the uploaded files")
    
    return "\n\n".join(all_text_parts)