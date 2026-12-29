# Uploaded files: how they are read, checked and named in file storage
# (FILE_STORE picks S3 or local disk; the bucket and folder come from the env).

from enum import StrEnum
from types import MappingProxyType

BYTES_PER_MB = 1024 * 1024
# Uploads are read, hashed and stored this many bytes at a time, never whole.
UPLOAD_CHUNK_BYTES = BYTES_PER_MB
# Room for the multipart boundaries and form fields around the file itself, on
# top of MAX_UPLOAD_MB, before the request-size guard refuses a request.
MULTIPART_OVERHEAD_BYTES = 256 * 1024
# The first bytes of an upload, checked against what its extension promises.
FILE_HEAD_BYTES = 8 * 1024
# A stored file's name: <folder>/<year>/<month>/<random hex><extension>. The
# user's file name is kept in the database, never in the storage key.
STORAGE_KEY_FORMAT = "{folder}/{year:04d}/{month:02d}/{token}{extension}"
STORAGE_TOKEN_BYTES = 16
# A file name as shown back to the user is cut to this length; one with nothing
# usable left is called this.
FILE_NAME_MAX_LENGTH = 200
DEFAULT_FILE_STEM = "upload"


# Kinds of file the app accepts, named by their extension.
class FileType(StrEnum):
    XLSX = ".xlsx"
    CSV = ".csv"
    PDF = ".pdf"
    PNG = ".png"
    JPG = ".jpg"
    JPEG = ".jpeg"


# How each kind of file is sent back (Content-Type, by its extension), and anything else.
FILE_MEDIA_TYPES = MappingProxyType(
    {
        FileType.XLSX.value: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        FileType.CSV.value: "text/csv",
        FileType.PDF.value: "application/pdf",
        FileType.PNG.value: "image/png",
        FileType.JPG.value: "image/jpeg",
        FileType.JPEG.value: "image/jpeg",
    }
)
DEFAULT_MEDIA_TYPE = "application/octet-stream"
PDF_MEDIA_TYPE = FILE_MEDIA_TYPES[FileType.PDF.value]

# What each kind of file starts with (an .xlsx is a zip file; a CSV file is
# checked for NUL bytes instead).
JPEG_SIGNATURE = b"\xff\xd8\xff"
FILE_SIGNATURES = MappingProxyType(
    {
        FileType.XLSX: b"PK\x03\x04",
        FileType.PDF: b"%PDF-",
        FileType.PNG: b"\x89PNG\r\n\x1a\n",
        FileType.JPG: JPEG_SIGNATURE,
        FileType.JPEG: JPEG_SIGNATURE,
    }
)
# Text never holds a NUL byte: one near the start means a binary file renamed .csv.
NUL_BYTE = b"\x00"

# Folders inside the file storage, one per kind of record.
FOLDER_INWARDS = "inwards"
FOLDER_OFFERS = "offers"
FOLDER_LETTERHEAD = "letterhead"
# S3 uploads go in parts of this size (S3's smallest part is 5 MB), at most this
# many parts at once, so an upload holds at most 16 MB in memory.
S3_PART_BYTES = 8 * BYTES_PER_MB
S3_MAX_CONCURRENCY = 2

# Reading spreadsheets (.xlsx and .csv) one row at a time.
# The header row is looked for in this many rows at the top (title lines above it are skipped).
SHEET_HEADER_SEARCH_ROWS = 20
# Columns read per row; anything to the right is ignored.
SHEET_MAX_COLUMNS = 100
# The longest text a single cell may hold.
SHEET_MAX_CELL_CHARS = 1000
# Reading stops after this many empty rows in a row (formatting can stretch a
# sheet to a million empty rows).
SHEET_MAX_BLANK_RUN = 500
# An .xlsx is a zip: refuse one that would unpack to more than this, or has more
# parts than this (a "zip bomb" would otherwise fill memory while it is read).
XLSX_MAX_UNZIPPED_BYTES = 100 * BYTES_PER_MB
XLSX_MAX_ZIP_ENTRIES = 2000
# A CSV file's text encoding is guessed from the file itself: UTF-8 (with or
# without a byte-order mark), else Windows-1252 (Excel's "CSV" on Windows).
CSV_ENCODINGS = ("utf-8-sig", "cp1252")
# Separators a CSV file may use, and the bytes read to guess which one it is.
CSV_DELIMITERS = ",;\t"
CSV_SNIFF_BYTES = 64 * 1024

# Messages for an upload that can't be taken.
UPLOAD_WRONG_TYPE = "Upload a {fileTypes} file"
UPLOAD_EMPTY = "This file is empty"
UPLOAD_NOT_MATCHING = "This file isn't really a {fileType} file. Open it and save it again"
UPLOAD_TOO_LARGE = "This file is larger than {maxMb} MB"
# The form field a file is sent in: problems with the file are reported against it.
FILE_FIELD = "file"
UPLOAD_STORE_FAILED = "The file couldn't be saved. Try again in a minute"
FILE_NOT_STORED = "The file is no longer in storage"
FILE_READ_FAILED = "The file couldn't be read. Try again in a minute"
# Files are read back from storage this many bytes at a time.
DOWNLOAD_CHUNK_BYTES = BYTES_PER_MB
