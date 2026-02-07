
import pytesseract
from pdf2image import convert_from_path
from pathlib import Path
from config.settings import RAW_DIR, PARSED_DIR
from multiprocessing import Pool

# Explicit paths (avoid PATH issues)
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
POPPLER_PATH = r"D:\poppler\Library\bin"   # <-- Change if yours is diffe nt


def ocr_pdf(pdf_path, max_pages=None):
    """Run OCR on a PDF and return (text, pages_ocrd). Limits to max_pages if provided."""
    print(f"Converting PDF to images (OCR): {pdf_path}")

    images = convert_from_path(
        pdf_path,
        dpi=200,
        poppler_path=POPPLER_PATH
    )

    text_output = ""
    pages_ocrd = 0

    for i, image in enumerate(images):
        if max_pages is not None and i >= max_pages:
            break
        pages_ocrd += 1
        print(f"  OCR Page {i+1}")
        text = pytesseract.image_to_string(image)
        text_output += f"\n\n--- Page {i+1} ---\n\n"
        text_output += text

    return text_output, pages_ocrd


def process_pdf(pdf):
    # output_file = PARSED_DIR / f"{pdf.stem}.txt"
    # if output_file.exists():
    #     print(f"Skipping (already processed): {pdf}")
    #     return
    try:
        print(f"Running OCR: {pdf}")
        text, _ = ocr_pdf(pdf)
        # TODO: Insert text directly into the database here
        print(f"[DB INGESTION READY] Would ingest: {pdf}")
    except Exception as e:
        print(f"❌ ERROR processing: {pdf}")
        print("    ", e)

def main():
    print("===== OCR DEBUG START =====")
    print("RAW_DIR:", RAW_DIR)
    print("PARSED_DIR:", PARSED_DIR)
    print("TESSERACT PATH:", pytesseract.pytesseract.tesseract_cmd)
    print("POPPLER PATH:", POPPLER_PATH)
    print("===========================")

    if not RAW_DIR.exists():
        print("❌ RAW_DIR does not exist.")
        return

    # Only process PDFs inside any IMAGES folder or subfolder at any depth under RAW_DIR
    pdf_list = list(RAW_DIR.rglob("IMAGES/**/*.pdf"))
    # Remove duplicates
    pdf_list = list({p.resolve() for p in pdf_list})

    if not pdf_list:
        print("⚠️ No PDFs found in RAW_DIR.")
        return

    print(f"Found {len(pdf_list)} PDFs.\n")

    print("Starting parallel OCR with 6 workers...")
    with Pool(6) as pool:
        pool.map(process_pdf, pdf_list)
    print("\n===== OCR COMPLETE =====")


if __name__ == "__main__":
    main()
