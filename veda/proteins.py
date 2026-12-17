import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import re
from io import StringIO
from datetime import datetime
import time
try:
    from Bio import SeqIO
except Exception as e:
    SeqIO = None
    _bio_error = str(e)

from pathlib import Path

def _log_to_file(log_file_path, message):
    """Appends a timestamped message to the specified log file."""
    if log_file_path:
        with open(log_file_path, "a") as f:
            f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} - {message}\n")

#: The one column a FragPipe export must have by name. Compared
#: case-insensitively, so "Peptide Sequence" and "peptide sequence" are the
#: same column, but the words themselves have to match.
REQUIRED_COLUMNS = ("peptide sequence",)

#: The protein identifier is matched loosely instead, because FragPipe
#: calls it "Protein" in one export and "Protein ID" in another. Any column
#: whose name contains this word will do; an exact "protein" is preferred
#: when there is one, because that is the one carrying the species tag.
PROTEIN_COLUMN_HINT = "protein"

#: Optional, but checked when present: one standard amino acid or "-".
AMINO_ACID_COLUMNS = ("prev aa", "next aa")

#: Optional, but checked when present: digits, with ".,: -" allowed so a
#: multi-charge cell like "2, 3" passes.
NUMERIC_COLUMNS = ("start", "end", "peptide length", "charges")

#: The shortest peptide the pipeline will carry. Shorter rows are dropped
#: by `load_and_filter_fragpipe`, not refused -- an export is allowed to
#: contain them, it just loses them.
MIN_PEPTIDE_LENGTH = 8


def fragpipe_column_rules():
    """The schema contract, as data, for a client that wants to show it.

    Read out of the same constants `validate_fragpipe_file` enforces. A
    panel listing the columns by hand would be a second copy of this rule
    and would drift from the first the day either changes.
    """
    return {
        "required": [
            {"name": "Peptide Sequence",
             "match": "exact",
             "note": "The peptide, in standard one-letter amino acid "
                     f"codes. Rows shorter than {MIN_PEPTIDE_LENGTH} are "
                     "dropped."},
            {"name": "Protein",
             "match": "contains",
             "note": "\"Protein ID\" is fine. An exact \"Protein\" is "
                     "preferred: it carries the species tag the keyword "
                     "filter reads."},
        ],
        "optional": [
            {"name": "Prev AA", "match": "exact",
             "note": "One amino acid, or \"-\"."},
            {"name": "Next AA", "match": "exact",
             "note": "One amino acid, or \"-\"."},
            {"name": "Start", "match": "exact", "note": "A number."},
            {"name": "End", "match": "exact", "note": "A number."},
            {"name": "Peptide Length", "match": "exact", "note": "A number."},
            {"name": "Charges", "match": "exact",
             "note": "A number, or several: \"2, 3\" is fine."},
        ],
        "notes": [
            "Capitalisation is ignored; the words are not. A column named "
            "something else has to be renamed to the name here.",
            "Any other column is carried along and left alone.",
        ],
    }


def validate_fragpipe_file(df):
    """
    Validates that the DataFrame has the required columns for the pipeline.
    Performs a case-insensitive check.
    """
    error_logs = []

    if df.empty:
        return False, ["❌ Validation Error: The uploaded file is empty or could not be read correctly."]

    # --- 1. Check for required columns (case-insensitive) ---
    df_columns_lower = [c.lower() for c in df.columns]
    missing_cols = [col for col in REQUIRED_COLUMNS if col not in df_columns_lower]
    
    if missing_cols:
        error_logs.append(f"❌ Schema Error: The file is missing required columns: **{', '.join(missing_cols)}**.")

    # --- 2. Flexibly check for at least one protein identifier column ---
    protein_col_found = any(PROTEIN_COLUMN_HINT in col
                            for col in df_columns_lower)
    if not protein_col_found:
        error_logs.append("❌ Schema Error: A 'Protein' or 'Protein ID' column is required but was not found.")

    # --- 3. Check for data integrity in 'Peptide Sequence' column ---
    peptide_col_name = next((col for col in df.columns if col.lower() == 'peptide sequence'), None)
    if peptide_col_name:
        # Check for empty/null values first
        null_rows = df[df[peptide_col_name].isnull()]
        if not null_rows.empty:
            first_error_row = null_rows.index[0] + 2 # +1 for 0-index, +1 for header
            error_logs.append(
                f"❌ Data Error: The '{peptide_col_name}' column has an empty cell at or near **row {first_error_row}**."
            )

        # Regex for standard 20 amino acids.
        # This finds any character that is NOT one of the 20 standard amino acids.
        invalid_char_regex = r'[^ACDEFGHIKLMNPQRSTVWYU]'
        
        sequences_to_check = df[peptide_col_name].dropna().astype(str)
        invalid_rows = sequences_to_check[sequences_to_check.str.contains(invalid_char_regex, na=False)]
        
        if not invalid_rows.empty:
            first_error_index = invalid_rows.index[0]
            first_error_row = first_error_index + 2 # +1 for 0-index, +1 for header
            problematic_value = invalid_rows.iloc[0]
            error_logs.append(
                f"❌ Data Error: Invalid character found in column '{peptide_col_name}' at or near **row {first_error_row}**. "
                f"Value **'{problematic_value}'** contains non-standard amino acid codes."
            )
            
        # Check if ALL sequences are too short
        if not sequences_to_check.empty and (sequences_to_check.str.strip().str.len() < MIN_PEPTIDE_LENGTH).all():
            error_logs.append(f"❌ Data Error: All peptides in column '{peptide_col_name}' are shorter than {MIN_PEPTIDE_LENGTH} amino acids. The pipeline requires peptides >= {MIN_PEPTIDE_LENGTH} AAs.")

    # --- 4. Check other specific column data types ---
    # Amino Acid or '-' columns
    aa_cols_to_check = AMINO_ACID_COLUMNS
    aa_regex = r'[^ACDEFGHIKLMNPQRSTVWYU-]'
    for col_name_lower in aa_cols_to_check:
        col_name = next((c for c in df.columns if c.lower() == col_name_lower), None)
        if col_name:
            # Convert to string, handle potential float conversion from pandas (e.g., NaN)
            values_to_check = df[col_name].dropna().astype(str)
            invalid_rows = values_to_check[values_to_check.str.contains(aa_regex, na=False)]
            if not invalid_rows.empty:
                first_error_index = invalid_rows.index[0]
                first_error_row = first_error_index + 2
                problematic_value = invalid_rows.iloc[0]
                error_logs.append(
                    f"❌ Data Error: Invalid character in column '{col_name}' at or near **row {first_error_row}**. "
                    f"Value **'{problematic_value}'** should only be a standard amino acid or '-'."
                )

    # Numeric or '-' columns
    numeric_cols_to_check = NUMERIC_COLUMNS
    numeric_regex = r'[^0-9.,: -]'
    for col_name_lower in numeric_cols_to_check:
        col_name = next((c for c in df.columns if c.lower() == col_name_lower), None)
        if col_name:
            values_to_check = df[col_name].dropna().astype(str)
            invalid_rows = values_to_check[values_to_check.str.contains(numeric_regex, na=False)]
            if not invalid_rows.empty:
                first_error_index = invalid_rows.index[0]
                first_error_row = first_error_index + 2
                problematic_value = invalid_rows.iloc[0]
                error_logs.append(
                    f"❌ Data Error: Invalid character in column '{col_name}' at or near **row {first_error_row}**. "
                    f"Value **'{problematic_value}'** should only be a number, '.', ',', ':', space, or '-'."
                )

    if error_logs:
        return False, error_logs
    else:
        return True, ["✅ File format validated successfully."]


def load_raw_dataframe(file_path):
    """
    Robustly loads a dataframe from TSV, CSV, or Excel, handling bad lines and engine versions.
    Returns the dataframe or raises an Exception.
    """
    csv_kwargs = {}
    try:
        pd_major, pd_minor = map(int, pd.__version__.split('.')[:2])
        if pd_major > 1 or (pd_major == 1 and pd_minor >= 3):
            csv_kwargs['on_bad_lines'] = 'skip'
        else:
            csv_kwargs['error_bad_lines'] = False
            csv_kwargs['warn_bad_lines'] = True
    except Exception:
        csv_kwargs['error_bad_lines'] = False

    if str(file_path).endswith('.tsv'):
        df = pd.read_csv(file_path, sep='\t', **csv_kwargs)
        # If parsing failed (e.g. wrong separator resulted in 1 column), try sniffing
        if df.shape[1] < 2:
            try:
                df = pd.read_csv(file_path, sep=None, engine='python', **csv_kwargs)
            except: pass
    elif str(file_path).endswith(('.xlsx', '.xls')):
        df = pd.read_excel(file_path)
    else:
        # Fallback for .csv files that might be named .tsv or vice-versa
        df = pd.read_csv(file_path, sep=None, engine='python', **csv_kwargs)
    
    return df

def load_and_filter_fragpipe(file_path, selected_keywords, log_file_path=None):
    """
    1. Loads FragPipe output (TSV or Excel).
    2. Filters rows where Protein ID contains ANY of the selected keywords.
    3. Fetches sequences from UniProt if not present.
    """
    log = []
    
    _log_to_file(log_file_path, f"--- Starting validation and filtering for {file_path.name} ---")
    # 1. Load Data
    try:
        df = load_raw_dataframe(file_path)

    except FileNotFoundError as e:
        msg = f"❌ File Load Error: The file '{file_path.name}' was not found."
        _log_to_file(log_file_path, msg)
        return None, [msg], {}
    except pd.errors.ParserError as e:
        msg = f"❌ File Format Error: Could not parse '{file_path.name}'. It may be corrupted or not a valid TSV/CSV."
        _log_to_file(log_file_path, f"{msg} Details: {e}")
        return None, [msg], {}
    except Exception as e:
        msg = f"❌ File Load Error: An unexpected error occurred reading '{file_path.name}'. Details: {e}"
        _log_to_file(log_file_path, f"{msg} Details: {e}")
        return None, [msg], {}

    # 2. Validate DataFrame structure
    is_valid, validation_log = validate_fragpipe_file(df)
    log.extend(validation_log)
    _log_to_file(log_file_path, validation_log[0])
    if not is_valid:
        return None, log, {}

    # Normalize columns to lowercase for safety AFTER validation
    df.columns = [c.lower().strip() for c in df.columns]
    
    # Fix for Streamlit Arrow serialization error: 'charges' column often contains "2, 3"
    if 'charges' in df.columns:
        df['charges'] = df['charges'].astype(str)

    # Filter out peptides shorter than 8 amino acids
    peptide_col_name = next((c for c in df.columns if 'peptide' in c and 'seq' in c), None)
    if peptide_col_name:
        n_before_len = len(df)
        df = df[df[peptide_col_name].astype(str).str.strip().str.len()
                >= MIN_PEPTIDE_LENGTH].copy()
        n_after_len = len(df)
        if n_before_len > n_after_len:
            msg = (f"ℹ️ Filtered out {n_before_len - n_after_len} peptides "
                   f"shorter than {MIN_PEPTIDE_LENGTH} amino acids.")
            log.append(msg)
            _log_to_file(log_file_path, msg)
        
        if df.empty:
            msg = "❌ Error: No peptides remained after filtering out sequences shorter than 8 amino acids."
            log.append(msg)
            _log_to_file(log_file_path, msg)
            return None, log, {}

    # Identify the Protein Column
    # Prioritize exact 'protein' column, as it usually contains the full identifier with species tag.
    df_cols_lower = df.columns.tolist()
    if 'protein' in df_cols_lower:
        prot_col = 'protein'
    else:
        # Fallback to original broader search if 'protein' is not an exact match
        prot_col = next((c for c in df_cols_lower if 'protein' in c and 'prob' not in c), None)
    
    if not prot_col and not df.empty:
        msg = "❌ Error: Could not find a suitable 'Protein' or 'Protein ID' column in file."
        log.append(msg)
        _log_to_file(log_file_path, msg)
        return None, log, {}
    log.append(f"✅ Loaded {len(df)} rows from '{file_path.name}'. Using protein column: '{prot_col}'")

    # Extract all found species tags for reporting (before filtering)
    potential_species = set()
    meta_cols = [c for c in df.columns if any(x in c for x in ['protein', 'gene', 'entry', 'organism'])]
    for c in meta_cols:
        unique_vals = df[c].dropna().astype(str).unique()
        for val in unique_vals:
            matches = re.findall(r'_([A-Z0-9]+)(?:$|\||\s)', val.upper())
            if matches: potential_species.update(matches)
    found_species_tags = sorted(list(potential_species))

    # 2. Filter by Species
    # Logic: If user selects 'THEPA', keep rows containing 'THEPA'
    if selected_keywords:
        # Create a regex pattern: "THEPA|BOVIN|HUMAN"
        pattern = "|".join(selected_keywords)
        initial_count = len(df)
        
        mask = pd.Series(False, index=df.index)
        for c in meta_cols:
            df[c] = df[c].astype(str)
            mask = mask | df[c].str.contains(pattern, case=False, na=False)
            
        df_filtered = df[mask].copy()
        
        if df_filtered.empty:
            found_list = found_species_tags[:20] # Top 20 for display
            
            msg = f"❌ No proteins remained after filtering."
            msg += f"\n\n**Selected Filters:** {', '.join(selected_keywords)}"
            msg += f"\n\n**Found Species Tags in File:** {', '.join(found_list) if found_list else 'None detected'}"
            
            log.append(msg)
            _log_to_file(log_file_path, msg)
            return None, log, {"found_species_tags": found_species_tags}

        msg = f"🔍 Filtering for [{pattern}]: {initial_count} -> {len(df_filtered)} proteins remaining."
        log.append(msg)
        _log_to_file(log_file_path, msg)
        df = df_filtered
    else:
        msg = "⚠️ No species selected. Keeping all proteins."
        log.append(msg)
        _log_to_file(log_file_path, msg)

    if df.empty:
        msg = "❌ No proteins remained after filtering."
        log.append(msg)
        _log_to_file(log_file_path, msg)
        return None, log, {"found_species_tags": found_species_tags}

    # 3. Clean IDs and Prepare for Fetching
    # FragPipe format: "sp|Q9XYZ|NAME_SPECIES" -> We need "Q9XYZ"
    def extract_uniprot(row):
        # First try 'mapped proteins' if it exists (often contains true UniProt IDs for custom genome searches)
        if 'mapped proteins' in df.columns:
            mapped_val = str(row.get('mapped proteins', '')).split(',')[0].strip()
            if '|' in mapped_val:
                return mapped_val.split('|')[1]
                
        # Fallback to the main protein column
        s = str(row[prot_col])
        if "|" in s:
            parts = s.split("|")
            if len(parts) > 1:
                return parts[1] # The ID is usually the 2nd part
        return s

    df.loc[:, 'UniProtID'] = df.apply(extract_uniprot, axis=1)
    
    # Aggregate peptides before deduplication
    peptide_col = next((c for c in df.columns if 'peptide' in c and 'seq' in c), None)
    peptides_map = {}
    if peptide_col:
        peptides_map = df.groupby('UniProtID')[peptide_col].apply(lambda x: list(set(x))).to_dict()

    # Remove duplicates based on ID
    n_before = len(df)
    df = df.drop_duplicates(subset=['UniProtID']).copy()
    n_after = len(df)
    
    if peptides_map:
        df.loc[:, 'Initial_Peptides'] = df['UniProtID'].map(peptides_map)

    if n_before > n_after:
        msg = f"ℹ️ Consolidated {n_before} peptide rows into {n_after} unique proteins."
        log.append(msg)
        _log_to_file(log_file_path, msg)
    
    return df, log, {"n_peptides": n_before, "n_proteins": n_after, "found_species_tags": found_species_tags}

#: Where an accession's FASTA comes from. A module constant rather than an
#: f-string in the loop so a test can point it at a local server and
#: exercise the throttling path for real; the comment in the loop explains
#: why it is rest.uniprot.org and not the legacy www.uniprot.org path.
UNIPROT_FASTA_URL = "https://rest.uniprot.org/uniprotkb/{uid}.fasta"


class _ReportingRetry(Retry):
    """urllib3's Retry, with a hook so that waiting is not done in silence.

    A 429 is handled *inside* one `session.get()`: urllib3 sleeps for the
    backoff and tries again without ever returning, so the fetch loop below
    cannot reach its progress callback and the counter sits on one accession
    for as long as the throttling lasts. A real run stalled 69 seconds on a
    single protein and then completed all 125 -- but from the progress bar
    those 69 seconds were indistinguishable from a hang, and got reported as
    one.

    The hook fires on each retry, before the sleep, which is the only point
    inside that window where anything can be said.

    `new()` is overridden because urllib3 rebuilds the Retry for every
    attempt out of its own known fields; without this the hook would survive
    exactly one retry, which is the one case where it does not matter.
    """

    def __init__(self, *args, on_wait=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.on_wait = on_wait

    def new(self, **kw):
        kw.setdefault("on_wait", self.on_wait)
        return super().new(**kw)

    def increment(self, method=None, url=None, response=None, error=None,
                  _pool=None, _stacktrace=None):
        nxt = super().increment(method, url, response, error,
                                _pool, _stacktrace)
        if self.on_wait is not None:
            # Nothing here may break the fetch: this is commentary on a
            # retry, and a bug in it must not cost the retry itself.
            try:
                delay = nxt.get_backoff_time()
                if response is not None:
                    after = self.get_retry_after(response)
                    if after:
                        delay = after
                self.on_wait(getattr(response, "status", None), delay,
                             getattr(error, "__class__", type(None)).__name__)
            except Exception:
                pass
        return nxt


def fetch_sequences_batch(df, log_file_path=None, progress_callback=None,
                          wait_callback=None):
    """
    Fetches missing sequences from UniProt for the dataframe.
    Returns the dataframe, logs, a cancellation boolean, and a list of failed IDs.

    `wait_callback(uid, status, delay, attempt)` is called when UniProt
    throttles and urllib3 is about to sleep. It exists because that sleep
    happens inside a single request and would otherwise freeze the progress
    counter with no explanation. Optional: callers that do not pass one get
    the previous behaviour exactly.
    """
    if SeqIO is None:
        return df, [f"❌ Missing Dependency: 'biopython' failed to load. Error: {_bio_error}. Please run `pip install biopython`."], False, []

    if 'UniProtID' not in df.columns:
        return df, ["❌ No UniProtID column found."], False, []
    
    df = df.copy()
    batch_start_time = time.time()
    _log_to_file(log_file_path, f"--- Starting UniProt sequence fetch ---")
    ids_to_fetch = df['UniProtID'].unique().tolist()
    msg = f"🌐 Attempting to fetch sequences for {len(ids_to_fetch)} unique proteins..."
    log = [msg]
    _log_to_file(log_file_path, msg)
    sequences = {}
    
    success_count = 0
    fetched_count = 0
    total_bytes = 0
    total_time = 0
    was_cancelled = False
    failed_ids = []
    
    # UniProt rate-limits, and a bare loop over the accession list trips it:
    # fetching 635 proteins earned HTTP 429 on 489 of them plus 6 read
    # timeouts, after which this function dropped the failures with a warning
    # and let the pipeline run on 140 proteins -- 22% of the input -- with
    # nothing downstream able to tell. Retrying on 429/5xx with exponential
    # backoff (urllib3 honours Retry-After when the server sends one) fixes
    # the throttling; the timeout goes from 5s to 30s because a throttled
    # response is slow rather than absent.
    #
    # The URL is rest.uniprot.org directly rather than the legacy
    # www.uniprot.org/uniprot/ path, which 302s to exactly this endpoint and
    # so doubled both the latency and the request count.
    # Which accession the hook below is talking about. The retry happens
    # deep inside requests, which knows the URL but not that this loop calls
    # it an accession, so the loop leaves the name here for it.
    current = {"uid": None, "attempt": 0}

    def on_wait(status, delay, _error):
        current["attempt"] += 1
        reason = (f"HTTP {status}" if status else "no response")
        message = (f"UniProt is throttling: {reason} for {current['uid']}. "
                   f"Waiting {delay:.0f}s, attempt {current['attempt']} of 5.")
        _log_to_file(log_file_path, message)
        if wait_callback:
            wait_callback(current["uid"], status, delay, current["attempt"])

    retry = _ReportingRetry(total=5, backoff_factor=1.0,
                            status_forcelist=(429, 500, 502, 503, 504),
                            allowed_methods=frozenset(["GET"]),
                            respect_retry_after_header=True,
                            raise_on_status=False, on_wait=on_wait)
    with requests.Session() as s:
        # Both schemes. The retry policy is about how UniProt behaves under
        # load, not about TLS, and mounting it on https alone meant that
        # pointing UNIPROT_FASTA_URL at anything else -- a mirror, a test
        # server -- silently dropped the retries along with the scheme.
        adapter = HTTPAdapter(max_retries=retry)
        s.mount("https://", adapter)
        s.mount("http://", adapter)
        for i, uid in enumerate(ids_to_fetch):
            fetched_count = i + 1
            current["uid"], current["attempt"] = uid, 0
            _log_to_file(log_file_path, f"Fetching {uid}...")
            start_time = time.time()
            try:
                r = s.get(UNIPROT_FASTA_URL.format(uid=uid), timeout=30)
                
                # Measure time and size for speed calculation
                end_time = time.time()
                total_time += (end_time - start_time)
                total_bytes += len(r.content) if r.content else 0

                if r.status_code == 200:
                    rec = SeqIO.read(StringIO(r.text), "fasta")
                    sequences[uid] = str(rec.seq)
                    success_count += 1
                else:
                    _log_to_file(log_file_path, f"Failed to fetch {uid}. Status: {r.status_code}")
                    failed_ids.append(uid)
            except requests.exceptions.RequestException as e:
                _log_to_file(log_file_path, f"Error fetching {uid}: {e}")
                failed_ids.append(uid)
            except Exception as e:
                _log_to_file(log_file_path, f"Error fetching {uid}: {e}")
                failed_ids.append(uid)
            
            # Call the callback function to update the UI
            if progress_callback:
                speed_kbs = (total_bytes / total_time) / 1024 if total_time > 0 else 0
                signal = progress_callback(fetched_count, speed_kbs, uid)
                if signal == "cancel":
                    was_cancelled = True
                    break # Exit the loop
    
    df['Sequence'] = df['UniProtID'].map(sequences)
    final_df = df.dropna(subset=['Sequence'])
    msg = f"✅ Successfully fetched {success_count} sequences."
    log.append(msg)
    _log_to_file(log_file_path, msg)

    if len(final_df) < len(df):
        msg = f"⚠️ Dropped {len(df) - len(final_df)} proteins due to fetch failure."
        log.append(msg)
        _log_to_file(log_file_path, msg)
    
    batch_elapsed = time.time() - batch_start_time
    _log_to_file(log_file_path, f"--- Sequence fetch complete. {len(final_df)} proteins have sequences. Elapsed: {batch_elapsed:.2f}s ---")
    return final_df, log, was_cancelled, failed_ids

def generate_peptide_fasta(file_path, output_path, selected_keywords=None):
    """
    Generates a peptide FASTA file from the FragPipe output.
    Reads the file, filters by species (if keywords provided), and writes >ProteinIDpepCount format.
    """
    try:
        # 1. Load Data (Robust load logic similar to load_and_filter_fragpipe)
        df = load_raw_dataframe(file_path)
        
        # 2. Normalize columns
        df.columns = [c.lower().strip() for c in df.columns]
        
        # 3. Identify Columns
        pep_col = next((c for c in df.columns if 'peptide' in c and 'seq' in c), None)
        
        # Prioritize exact 'protein' column, as it usually contains the full identifier with species tag.
        df_cols_lower = df.columns.tolist()
        if 'protein' in df_cols_lower:
            prot_col = 'protein'
        else:
            # Fallback to original broader search if 'protein' is not an exact match
            prot_col = next((c for c in df_cols_lower if 'protein' in c and 'prob' not in c), None)

        if not pep_col or not prot_col:
            return False, f"Required columns (Peptide Sequence, Protein) not found."

        # 4. Filter by Species (if keywords provided)
        if selected_keywords:
            pattern = "|".join(selected_keywords)
            
            initial_count = len(df)
            
            meta_cols = [c for c in df.columns if any(x in c for x in ['protein', 'gene', 'entry', 'organism'])]
            mask = pd.Series(False, index=df.index)
            for c in meta_cols:
                df[c] = df[c].astype(str)
                mask = mask | df[c].str.contains(pattern, case=False, na=False)
                
            df = df[mask].copy()
            if df.empty:
                return False, f"❌ Error: 0 of {initial_count} peptides remained after filtering for species '{', '.join(selected_keywords)}'. Please check if the 'Protein' column contains these keywords."

        # 5. Write FASTA
        protein_counts = {}
        written_count = 0
        seen_peptides = set()
        with open(output_path, 'w') as f:
            for _, row in df.iterrows():
                protein = str(row[prot_col]).strip()
                sequence = str(row[pep_col]).strip()
                
                if not protein or not sequence or protein.lower() == 'nan':
                    continue
                
                # Filter short sequences (NetMHCpan/IIpan require >= 8)
                if len(sequence) < 8:
                    continue
                
                # Deduplicate exact sequence matches for the same protein
                pep_hash = f"{protein}_{sequence}"
                if pep_hash in seen_peptides:
                    continue
                seen_peptides.add(pep_hash)
                
                count = protein_counts.get(protein, 0) + 1
                protein_counts[protein] = count
                
                f.write(f">{protein}pep{count}\n{sequence}\n")
                written_count += 1
                
        if written_count == 0 and not df.empty:
            return True, f"⚠️ Generated {output_path.name} with 0 peptides. All {len(df)} filtered peptides were duplicates or shorter than 8 amino acids."
        
        return True, f"✅ Generated {output_path.name} with {written_count} unique peptides (removed duplicates and sequences < 8 AA)."

    except Exception as e:
        return False, f"❌ Error generating FASTA: {e}"


# Headers in peptide.fasta are written by generate_peptide_fasta below as
# "<protein column value>pep<n>", e.g. "sp|O75822|EIF3J_HUMANpep1". The UniProt
# accession is therefore already sitting in every header -- the MHC binder
# summary just never carried it across, so that CSV named peptides with no way
# to tell which protein each one came from.
_PEP_HEADER_SUFFIX = re.compile(r"pep\d+$")


#: UniProt's documented FASTA-header suffixes. The description ends at the
#: first of them; `GN=` is the gene, which exists in no other source when
#: the project was started from a protein FASTA rather than a workbook.
_UNIPROT_TAGS = re.compile(r"\s+(OS|OX|GN|PE|SV)=")
_UNIPROT_GENE = re.compile(r"\bGN=(\S+)")


def uniprot_fields(description):
    """('Outer membrane protein A OS=... GN=ompA PE=1') -> (desc, gene).

    A header that carries none of the tags is not a UniProt one, and comes
    back whole with no gene -- which is what a plain FASTA header should
    do.
    """
    description = (description or "").strip()
    if not description:
        return "", ""
    gene = _UNIPROT_GENE.search(description)
    cut = _UNIPROT_TAGS.search(description)
    text = description[:cut.start()].strip() if cut else description
    return text, (gene.group(1) if gene else "")


def split_fragpipe_header(header):
    """'sp|O75822|EIF3J_HUMANpep1' -> ('sp|O75822|EIF3J_HUMAN', 'O75822', 'EIF3J_HUMAN').

    Returns (protein, accession, entry_name, description).

    The identifier ends at the first space. A FragPipe peptide header has
    no space in it, so this changes nothing there -- but a protein FASTA's
    header is `sp|P0A910|OMPA_ECOLI Outer membrane protein A OS=... GN=...`,
    and without the cut the whole sentence became the entry name. The rest
    is the description, which is the one thing a project with no workbook
    otherwise has no source for at all.
    """
    text = _PEP_HEADER_SUFFIX.sub("", str(header).strip())
    protein, _, description = text.partition(" ")
    description = description.strip()
    accession, entry = "", ""
    parts = protein.split("|")
    if len(parts) >= 3:
        accession, entry = parts[1].strip(), parts[2].strip()
    elif len(parts) == 2:
        accession = parts[1].strip()
    else:
        accession = protein
    return protein, accession, entry, description


def build_peptide_protein_index(pep_fasta, workbook=None, keywords=None, wanted=None):
    """Map each peptide to the protein(s) it came from, for annotating results.

    peptide.fasta is the authority for what was actually submitted to NetMHC,
    and its headers already carry the accession. `workbook` (the uploaded
    FragPipe file) is then used, when given and readable, to add gene and
    description -- the columns that only exist upstream.

    A peptide can legitimately map to more than one protein, because
    generate_peptide_fasta de-duplicates per protein rather than globally, so
    every field is a list; callers join them for display.

    `wanted`, if given, restricts the index to that set of peptide sequences.
    """
    pep_fasta = Path(pep_fasta)
    index = {}

    def _attach(sequence, header):
        protein, accession, entry, tail = split_fragpipe_header(header)
        description, gene = uniprot_fields(tail)
        rec = index.setdefault(sequence, {"headers": [], "proteins": [],
                                          "accessions": [], "entries": [],
                                          "genes": [], "descriptions": [],
                                          "uniprot_ids": []})
        if header not in rec["headers"]:
            rec["headers"].append(header)
        for key, val in (("proteins", protein),
                         ("accessions", accession),
                         ("entries", entry),
                         ("descriptions", description),
                         ("genes", gene)):
            if val and val not in rec[key]:
                rec[key].append(val)

    records = []
    if pep_fasta.exists():
        header, lines = None, []
        with open(pep_fasta, "r") as f:
            for line in f:
                line = line.strip()
                if line.startswith(">"):
                    if header is not None:
                        records.append((header, lines))
                    header, lines = line[1:], []
                elif line and header is not None:
                    lines.append(line)
                    if wanted is None or line in wanted:
                        _attach(line, header)
        if header is not None:
            records.append((header, lines))

    # A peptide that is not a whole record of its own is still in there.
    #
    # In FragPipe mode `peptide.fasta` holds one peptide per record and the
    # pass above finds every one of them. In FASTA mode it is a byte copy of
    # the uploaded proteome, so its records are whole proteins and NetMHC's
    # peptides are windows cut out of them -- no line ever equals a peptide,
    # the index came back empty, and `mhc_filtered_summary.csv` published six
    # blank provenance columns and `N_Source_Proteins: 0` for every row. The
    # protein each peptide came from was in the file the whole time.
    #
    # Scanned by length rather than searched per peptide: the peptides are
    # all one of a handful of lengths, so one sweep of each protein answers
    # for all of them at once. Searching each peptide separately is
    # len(wanted) passes over the proteome.
    missing = {seq for seq in (wanted or ()) if seq not in index}
    if missing and records:
        by_length = {}
        for seq in missing:
            by_length.setdefault(len(seq), set()).add(seq)
        for header, lines in records:
            sequence = "".join(lines)
            for size, seqs in by_length.items():
                for start in range(len(sequence) - size + 1):
                    window = sequence[start:start + size]
                    if window in seqs:
                        _attach(window, header)

    # Optional enrichment: gene and description live only in the workbook.
    # Annotation is a bonus, so a failure here must never take the caller's
    # summary down with it.
    if workbook:
        try:
            df, _logs, _stats = load_and_filter_fragpipe(Path(workbook), keywords or [])
            if df is not None and not df.empty:
                pep_col = next((c for c in df.columns
                                if "peptide" in c and "seq" in c), None)
                gene_col = next((c for c in df.columns if c.strip() == "gene"), None)
                desc_col = next((c for c in df.columns if "description" in c), None)
                # load_and_filter_fragpipe collapses the workbook to one row
                # per UniProtID and hangs every peptide of that protein off
                # Initial_Peptides. Reading only the single peptide column
                # therefore annotates one peptide per protein -- 635 of 1369 on
                # the human run -- and leaves the rest blank. Walk the list.
                for _, row in df.iterrows():
                    peps = row.get("Initial_Peptides")
                    if not isinstance(peps, (list, tuple, set)):
                        peps = [row[pep_col]] if pep_col else []
                    fields = []
                    for col, key in ((gene_col, "genes"),
                                     (desc_col, "descriptions"),
                                     ("UniProtID", "uniprot_ids")):
                        if not col or col not in df.columns:
                            continue
                        val = str(row.get(col, "")).strip()
                        if val and val.lower() != "nan":
                            fields.append((key, val))
                    if not fields:
                        continue
                    for pep in peps:
                        rec = index.get(str(pep).strip())
                        if not rec:
                            continue
                        for key, val in fields:
                            if val not in rec[key]:
                                rec[key].append(val)
        except Exception:
            pass

    # extract_uniprot above resolves 'mapped proteins' ahead of the main protein
    # column, but generate_peptide_fasta writes the main protein column into the
    # peptide header. On the 1369-peptide human run those two disagree for 106
    # rows, so the accession in a peptide's header can name a protein that was
    # never fetched, while the protein that WAS fetched appears in no header.
    # uniprot_ids therefore holds the downstream key -- the one that joins to
    # proteins.fasta, DeepLoc, DeepTMHMM and Vaxign-ML results -- and accessions
    # holds what NetMHC actually saw. Where there is no workbook to consult they
    # are the same thing.
    for rec in index.values():
        if not rec["uniprot_ids"]:
            rec["uniprot_ids"] = list(rec["accessions"])

    return index
