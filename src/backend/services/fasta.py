"""Reading, splitting and length-filtering FASTA files.

Four of these lived in `src/main.py`, each with its own copy of the same
header/sequence walk. They are here because the API layer needs them (Step 1
uploads, the batched MHC runner, IL4Pred's 9-22 aa pre-filter) and because a
parser nobody can call in isolation is a parser nobody can check.

`iter_records` is the one walk the rest are built on. It is a generator: a
master protein FASTA can be tens of megabytes and there is never a reason to
hold all of it.
"""

import io
from pathlib import Path

import pandas as pd


def iter_records(source):
    """Yield `(header, sequence)` for each record.

    `source` is a path, a text stream, or bytes. The header is returned
    without its ">" and otherwise verbatim; the sequence is joined with no
    separator and no case or character normalisation, because callers
    disagree about what normalisation they want.

    A file that does not start with ">" yields nothing rather than guessing.
    """
    if isinstance(source, (bytes, bytearray)):
        stream = io.StringIO(source.decode("utf-8", errors="replace"))
        close = True
    elif isinstance(source, (str, Path)):
        stream = open(source, "r")
        close = True
    else:
        stream, close = source, False

    header, chunks = None, []
    try:
        for line in stream:
            line = line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if header is not None:
                    yield header, "".join(chunks)
                header, chunks = line[1:], []
            elif header is not None:
                chunks.append(line)
        if header is not None:
            yield header, "".join(chunks)
    finally:
        if close:
            stream.close()


def count_records(source):
    return sum(1 for _ in iter_records(source))


def parse_content(content_bytes):
    """Uploaded FASTA bytes as a DataFrame of UniProtID and Sequence.

    The id is the first whitespace-separated token of the header, which is
    the accession for a UniProt record and the whole header for anything
    else.
    """
    rows = [(header.split()[0] if header.split() else header, sequence)
            for header, sequence in iter_records(content_bytes)]
    return pd.DataFrame(rows, columns=["UniProtID", "Sequence"])


def split_batches(input_fasta, output_dir, batch_size=90):
    """Split a FASTA into `batch_N.fasta` files of `batch_size` records.

    This is what keeps NetMHCpan's memory flat over a large input: the tool
    is run once per batch rather than once over everything. Returns the batch
    files in order.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    batch_files = []
    handle, written, index = None, 0, 1
    try:
        for header, sequence in iter_records(input_fasta):
            if handle is None:
                target = output_dir / f"batch_{index}.fasta"
                handle = open(target, "w")
                batch_files.append(target)
            handle.write(f">{header}\n{sequence}\n")
            written += 1
            if written >= batch_size:
                handle.close()
                handle, written, index = None, 0, index + 1
    finally:
        if handle is not None and not handle.closed:
            handle.close()
    return batch_files


def filter_by_length(input_path, output_dir, min_len=None, max_len=None,
                     out_name="input_filtered.fasta"):
    """Write only the records whose length falls in range.

    Returns `(path, kept, total)`. Sequences are upper-cased and stop codons
    (`*`) removed before measuring, because a trailing `*` from a translation
    would otherwise count towards the length and push a peptide out of range.

    This is the guard in front of the Raghava tools. IL4Pred 2.0 in
    particular aborts the entire file if one peptide falls outside 9-22 aa,
    so the choice is to pre-filter or to lose the run.
    """
    input_path = Path(input_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / out_name

    kept = total = 0
    with open(output_path, "w") as out:
        for header, sequence in iter_records(input_path):
            total += 1
            sequence = sequence.strip().replace("*", "").upper()
            length = len(sequence)
            if min_len is not None and length < min_len:
                continue
            if max_len is not None and length > max_len:
                continue
            out.write(f">{header}\n{sequence}\n")
            kept += 1
    return output_path, kept, total


def length_report(input_path, min_len=None, max_len=None):
    """What a length filter would drop, without writing anything.

    Step 11 shows this before running so the user knows how many peptides
    IL4Pred will not see.
    """
    total = kept = short = long = 0
    for _, sequence in iter_records(input_path):
        total += 1
        length = len(sequence.strip().replace("*", "").upper())
        if min_len is not None and length < min_len:
            short += 1
        elif max_len is not None and length > max_len:
            long += 1
        else:
            kept += 1
    return {"total": total, "kept": kept,
            "too_short": short, "too_long": long}
