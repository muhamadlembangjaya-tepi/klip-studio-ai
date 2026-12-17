"""V0.6.3: conservative encoder-only retry policy, no media dependencies."""
import json
import re
import time

SUPPORTED = ('h264_nvenc', 'h264_qsv', 'libx264')
FAILURE_MARKER = 'KLIP_ENCODER_FAILURE:'

class RenderCancelled(ValueError):
    pass

class RenderFailure(ValueError):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(detail)

class EncoderFailure(RenderFailure):
    def __init__(self, encoder, code, detail):
        self.encoder = encoder
        super().__init__(code, detail)

# Reject ambiguous failures even when FFmpeg also emits cascading encoder errors.
NON_ENCODER = (
    ('STORAGE_FAILED', r'no space left|disk full|permission denied|access is denied|read-only file system|error writing (?:the )?(?:output|trailer)|error muxing|i/o error|input/output error|disk quota'),
    ('SOURCE_AUDIO_FAILED', r'decode audio sumber|audio sumber (?:kosong|tidak lengkap)|\[aac[^\]]*\].*(?:error|failed|invalid)'),
    ('SOURCE_INCOMPLETE', r'video sumber tidak lengkap|no frames'),
    ('SOURCE_DECODE_FAILED', r'cannot decode source|error (?:while |during )?decoding|error opening input|invalid data found when processing input|error submitting a packet to the decoder|corrupt(?:ed)? (?:frame|packet)|invalid nal unit'),
    ('AI_MODEL_FAILED', r'check video, model and seconds|model asset|model belum tersedia|failed to load model'),
    ('AI_RUNTIME_FAILED', r'detector\.detect_for_video|facelandmarker\.create_from_options|cv2\.error|mediapipe.*(?:runtimeerror|internal error)'),
    ('PROCESS_TIMEOUT', r'timeout|timed out|batas waktu'),
    ('USER_CANCELLED', r'dibatalkan pengguna|user cancel'),
)

# Only named video encoder diagnostics with explicit encoder-specific reasons.
ENCODER_PATTERNS = {
    'h264_nvenc': (
        ('ENCODER_RESOURCE_FAILED', r'cuda_error_out_of_memory|out of memory|resource temporarily unavailable|too many concurrent sessions|no free encode sessions'),
        ('ENCODER_UNAVAILABLE', r'cannot load (?:nvcuda|nvencodeapi|libcuda|libnvidia-encode)|no capable devices found|no nvenc capable devices|driver does not support.*nvenc|minimum required nvidia driver|unsupported device|cuda_error_no_device|nv_enc_err_no_encode_device'),
        ('ENCODER_INIT_FAILED', r'openencodesessionex failed|initializeencoder failed|failed to (?:open|initialize) nvenc|nv_enc_err_(?:unsupported_device|invalid_version|encoder_not_initialized)|cuinit.*failed'),
        ('ENCODER_RUNTIME_FAILED', r'nvencencodepicture failed|nv_enc_err_(?:device_not_exist|generic|encoder_busy)|error (?:submitting|encoding).*frame.*nvenc|failed to encode picture'),
    ),
    'h264_qsv': (
        ('ENCODER_RESOURCE_FAILED', r'mfx_err_memory_alloc|out of memory|resource temporarily unavailable|mfx_err_device_busy'),
        ('ENCODER_UNAVAILABLE', r'mfx_err_unsupported|no device available|no supported device|no suitable device|unsupported device|no implementation found'),
        ('ENCODER_INIT_FAILED', r'error initializing (?:an? |the )?(?:internal )?mfx session|error initializing (?:an? |the )?encoder|failed to (?:create|initialize) (?:an? |the )?(?:mfx|qsv|onevpl)|mfxvideoencode_init.*(?:error|failed)|error creating a mfx session'),
        ('ENCODER_RUNTIME_FAILED', r'mfx_err_device_(?:failed|lost)|mfx_err_gpu_hang|error submitting video frame to the encoder|error during encoding|mfxvideoencode_encodeframeasync.*(?:error|failed)'),
    ),
}

def nonencoder_code(text):
    for code, pattern in NON_ENCODER:
        if re.search(pattern, text, re.I):
            return code
    return 'UNKNOWN_ERROR'

def ffmpeg_failure(payload, expected_encoder):
    """Only the final FFmpeg process in adaptive_crop may send this envelope."""
    if not isinstance(payload, dict) or payload.get('encoder') != expected_encoder:
        return RenderFailure('UNKNOWN_ERROR', 'Diagnostik encoder tidak valid')
    code = payload.get('exit_code')
    stderr = payload.get('stderr')
    if type(code) is not int or code == 0 or not isinstance(stderr, str):
        return RenderFailure('UNKNOWN_ERROR', 'Diagnostik FFmpeg tidak lengkap')
    detail = f'FFmpeg exit {code}, encoder {expected_encoder}: ' + (stderr.strip()[-700:] or 'stderr kosong')
    blocked = nonencoder_code(stderr)
    if blocked != 'UNKNOWN_ERROR':
        return RenderFailure(blocked, detail)
    if payload.get('truncated') is not False:
        return RenderFailure('UNKNOWN_ERROR', detail)
    tag = re.compile(r'\[(?:vost#[^\]]*/)?' + re.escape(expected_encoder) + r'\s*@[^\]]*\]', re.I)
    for line in stderr.splitlines():
        if not tag.search(line):
            continue
        for category, pattern in ENCODER_PATTERNS.get(expected_encoder, ()):
            if re.search(pattern, line, re.I):
                return EncoderFailure(expected_encoder, category, detail)
    return RenderFailure('UNKNOWN_ERROR', detail)

def parse_failure_line(line, encoder):
    if not line.startswith(FAILURE_MARKER):
        return None
    try:
        return ffmpeg_failure(json.loads(line[len(FAILURE_MARKER):]), encoder)
    except (ValueError, TypeError):
        return RenderFailure('UNKNOWN_ERROR', 'Diagnostik FFmpeg tidak dapat dibaca')

def candidates_for(requested, available, blacklist):
    return tuple(e for e in SUPPORTED if e in available and e not in blacklist and (requested == 'auto' or requested == e))

def run_with_fallback(requested, available, blacklist, attempts, clip, run_attempt, check_cancel, on_event):
    """Return (encoder, result); only explicit encoder errors may advance."""
    check_cancel()
    candidates = candidates_for(requested, available, blacklist)
    if not candidates:
        raise RenderFailure('ENCODER_UNAVAILABLE', 'Tidak ada encoder AI kompatibel yang tersisa')
    for index, encoder in enumerate(candidates, 1):
        check_cancel()
        started = time.monotonic()
        entry = dict(clip=clip, attempt=index, encoder=encoder, status='running', error_code=None, detail='')
        attempts.append(entry)
        on_event(dict(entry))
        try:
            check_cancel()
            result = run_attempt(encoder, index)
            check_cancel()
        except Exception as exc:
            # Cancellation wins even if it raced an encoder failure.
            try:
                check_cancel()
            except RenderCancelled as cancelled:
                exc = cancelled
            entry.update(status='cancelled' if isinstance(exc, RenderCancelled) else 'failed',
                         error_code='USER_CANCELLED' if isinstance(exc, RenderCancelled) else getattr(exc, 'code', nonencoder_code(str(exc))),
                         detail=str(exc)[-800:], elapsed=round(time.monotonic()-started, 3))
            on_event(dict(entry))
            retry = (requested == 'auto' and isinstance(exc, EncoderFailure) and exc.encoder == encoder)
            if retry:
                blacklist.add(encoder)
            if not retry or index == len(candidates):
                raise exc
            check_cancel()
        else:
            entry.update(status='completed', elapsed=round(time.monotonic()-started, 3))
            on_event(dict(entry))
            return encoder, result
    raise AssertionError('unreachable')
