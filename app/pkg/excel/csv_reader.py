# Reads a CSV file record by record with Python's csv module, which handles
# quoted line breaks, a byte-order mark and old Mac line endings. The text
# encoding is found by decoding the file once, a chunk at a time; the separator
# is guessed from the first part of the file.

import codecs
import csv
import io
from collections.abc import Generator
from dataclasses import dataclass
from typing import BinaryIO

from app.pkg.excel.sheet_reader import CellLimits, SheetError, SheetReader, SheetRow

UNREADABLE_MESSAGE = "This file can't be read as a CSV file"
DEFAULT_DELIMITER = ","


@dataclass(frozen=True)
class CsvOptions:
    cells: CellLimits
    # tried in order; the first that decodes the whole file is used
    encodings: tuple[str, ...]
    # the separators the file may use
    delimiters: str
    sniffBytes: int
    chunkBytes: int


class CsvReader(SheetReader):
    def __init__(self, source: BinaryIO, options: CsvOptions) -> None:
        super().__init__(options.cells)
        self.source = source
        self.options = options

    def rows(self) -> Generator[SheetRow]:
        encoding = self.detectEncoding()
        delimiter = self.detectDelimiter(encoding)
        text = io.TextIOWrapper(self.source, encoding=encoding, newline="")
        try:
            records = csv.reader(text, delimiter=delimiter)
            for number, record in enumerate(records, start=1):
                yield self.rowOf(number, record)
        except (csv.Error, UnicodeDecodeError) as err:
            raise SheetError(UNREADABLE_MESSAGE) from err
        finally:
            # hand the file back to its owner instead of closing it
            if not self.source.closed:
                text.detach()

    # The first encoding that decodes every byte. Raises SheetError when none does.
    def detectEncoding(self) -> str:
        for encoding in self.options.encodings:
            if self.decodesCleanly(encoding):
                return encoding
        raise SheetError("This file's text encoding isn't supported. Save it as CSV UTF-8")

    def decodesCleanly(self, encoding: str) -> bool:
        decoder = codecs.getincrementaldecoder(encoding)(errors="strict")
        self.source.seek(0)
        try:
            while chunk := self.source.read(self.options.chunkBytes):
                decoder.decode(chunk)
            decoder.decode(b"", final=True)
        except UnicodeDecodeError:
            return False
        finally:
            self.source.seek(0)
        return True

    def detectDelimiter(self, encoding: str) -> str:
        sample = self.source.read(self.options.sniffBytes).decode(encoding, errors="ignore")
        self.source.seek(0)
        try:
            return csv.Sniffer().sniff(sample, delimiters=self.options.delimiters).delimiter
        except csv.Error:
            return DEFAULT_DELIMITER
