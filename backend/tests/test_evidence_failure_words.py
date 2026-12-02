"""Every stored failure on live (8 Nov) reads in plain words with no address or HTTP status, and the stored text is
kept unchanged."""
import pytest

from services.evidence_failure_words import plain_failure

LIVE = [
    "Client error '400 Bad Request' for url 'http://localhost:8003/cases/b6fe7c6b-7783-4769-93d7-a8571003a6f2/files'\n"
    "For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/400",
    "Error code: 429 - {'error': {'message': 'You have no credits remaining. Add credits to continue using the API.'}}",
    "Batch task cancelled (worker timeout or shutdown). Safe to retry.",
    "OCR failed on PDF page 3: Tesseract process timeout",
    "Processing failed",
    "Unsupported file type: .dotx",
    "Orphaned: queued 2026-10-01 but never picked up by a worker. Marked failed 2026-10-20.",
    "OCR failed on PDF page 1: page exceeds the configured OCR pixel limit even at 150 dpi",
    "Client error '429 Too Many Requests' for url 'https://api.deepseek.com/chat/completions'",
    "Error code: 400 - {'error': {'message': 'Total number of tokens in instructions exceeds the limit'}}",
    "Error code: 429 - {'error': {'message': 'You exceeded your current quota, please check your plan'}}",
    "All connection attempts failed",
    "Office document is not a valid ZIP-based file",
    "Unsupported image format/type",
    "The processing service refused this file (Part exceeded maximum size of 1024KB.)",
]


@pytest.mark.parametrize('error', LIVE)
def test_live_failures_read_plainly(error):
    words = plain_failure(error)
    assert words and 'http' not in words and 'localhost' not in words and 'Error code' not in words
    assert '400' not in words and '429' not in words


def test_the_sb4_refusal_says_it_can_be_processed_again():
    assert plain_failure(LIVE[0]).endswith('You can process it again.')
    assert 'Part exceeded maximum size' in plain_failure(LIVE[-1])


def test_no_error_no_words_and_unknown_text_kept():
    assert plain_failure(None) is None
    assert plain_failure('Password-protected PDF') == 'Password-protected PDF'


def test_a_batch_that_could_not_reach_the_ai_service_says_so():
    # 11 Nov: httpx.ConnectTimeout has no text; the engine now stores its name.
    assert 'could not be reached' in plain_failure('Batch pipeline failed: ConnectTimeout')


def test_a_picture_that_timed_out_twice_says_the_server_was_busy():
    """The engine tries a picture's OCR twice (evidence-engine extract_text._image_ocr_with_one_retry); the old words
    called a camera photo a "scanned page" and did not say the file was not at fault."""
    words = plain_failure('Tesseract process timeout on both tries for this picture')
    assert words.startswith('Reading the text in this picture took too long twice. The server was busy')
    assert 'scanned page' in plain_failure('OCR failed on PDF page 3: Tesseract process timeout')


def test_a_file_that_failed_because_deepseek_ran_out_of_credit_says_so_and_what_to_do():
    """30 Nov to 1 Dec 2026: the two texts stored on 50 failed files read "Processing failed" before (lx-credits)."""
    stored = ("Client error '402 Payment Required' for url 'https://api.deepseek.com/chat/completions'\n"
              "For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/402")
    for error in (stored, 'Batch pipeline failed: ' + stored):
        words = plain_failure(error)
        assert words.startswith('DeepSeek, the service that reads documents, had run out of credit')
        assert 'The file is fine' in words and 'credit is added' in words
        assert '402' not in words and 'http' not in words and '\u2014' not in words
