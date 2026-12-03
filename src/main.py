import streamlit as st
import os
import re
from pathlib import Path
import json
import base64
import time
import pandas as pd
import shutil
import zipfile
import socket
import sys
import subprocess
import math
from concurrent.futures import ThreadPoolExecutor
import psutil
import datetime
import traceback

# --- Imports ---
import config
from backend import PipelineManager
from backend import proteins  # Make sure proteins.py is inside /backend
from backend import ui_logic  # Make sure ui_logic.py is inside /backend
from backend import pipeline
from backend import parsers
from backend import results as tool_results
from backend import veda_log
from backend.workers import vaxign_worker, deeploc_worker, gibbscluster_worker
import dashboard
import ui
import widgets
from backend import projects as projects_mod

# -----------------------------
# Streamlit Configuration
# -----------------------------
st.set_page_config(
    page_title="VEDA Command Center",
    layout="wide",
    initial_sidebar_state="expanded"
)

# --- Compatibility Check for Python 3.7 & Protobuf ---
if sys.version_info[:2] == (3, 7):
    try:
        import google.protobuf
        if google.protobuf.__version__.startswith("4"):
            msg = "CRITICAL: Protobuf 4.x detected on Python 3.7. This causes RecursionErrors. Run: pip install protobuf==3.20.3"
            print(msg)
            st.error(msg)
    except (ImportError, Exception):
        pass

def safe_rerun():
    """Helper to handle Streamlit version differences for rerun."""
    if hasattr(st, "rerun"):
        st.rerun()
    else:
        st.experimental_rerun()

def set_step(step_name):
    """Callback to safely update the pipeline step."""
    st.session_state.pipeline_step_radio = step_name

def get_project_metadata(project_path):
    """Safely read project_data.json"""
    p_data = project_path / "project_data.json"
    if p_data.exists():
        try:
            with open(p_data, 'r') as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

@st.cache_data(show_spinner=False)
def parse_fasta_content(content_bytes):
    """Parses FASTA content bytes into a DataFrame."""
    ids = []
    seqs = []
    curr_id = None
    curr_seq = []
    
    import io
    text_stream = io.StringIO(content_bytes.decode("utf-8"))
    
    for line in text_stream:
        line = line.strip()
        if not line: continue
        if line.startswith(">"):
            if curr_id:
                ids.append(curr_id)
                seqs.append("".join(curr_seq))
            curr_id = line[1:].split()[0]
            curr_seq = []
        else:
            curr_seq.append(line)
    if curr_id:
        ids.append(curr_id)
        seqs.append("".join(curr_seq))
        
    return pd.DataFrame({'UniProtID': ids, 'Sequence': seqs})

def get_size_str(path):
    """Returns formatted file size string."""
    path = Path(path)
    if not path.exists(): return "0 B"
    size = path.stat().st_size
    if size < 1024: return f"{size} B"
    elif size < 1024*1024: return f"{size/1024:.2f} KB"
    else: return f"{size/(1024*1024):.2f} MB"

def plain_message(msg):
    """A backend log line with its status emoji taken off the front.

    `proteins.load_and_filter_fragpipe` marks its messages with a tick or a
    cross, and the caller tests for the cross to decide which alert to put it
    in. The marker therefore has to stay in the string -- but Streamlit draws
    its own icon on the alert, so showing the emoji as well gave every
    validation message two of them.
    """
    return str(msg).lstrip("\u274c\u2705\u26a0\ufe0f ").strip()


def show_file_info(label, path):
    """One row of a step's file listing: name, present or missing, path, size.

    The pill and the path are drawn by `ui.file_line` so they take the
    theme's colours and line up down the page; this used to be one markdown
    sentence with a tick emoji in the middle of it.
    """
    if path is None:
        st.markdown(ui.file_line(label, None, present=False),
                    unsafe_allow_html=True)
        return
    path = Path(path)
    present = path.exists()
    try:
        disp_path = path.relative_to(PROJECT_PATH)
    except Exception:
        disp_path = path.name
    st.markdown(
        ui.file_line(label, str(disp_path), get_size_str(path), present),
        unsafe_allow_html=True)

def get_cpu_temperature():
    """Attempts to find a valid CPU temperature."""
    try:
        temps = psutil.sensors_temperatures()
        if not temps: return "N/A"
        # Priority list for sensor names
        priority_names = ['coretemp', 'k10temp', 'zenpower', 'acpitz']
        # 1. Try priority sensors first
        for name in priority_names:
            if name in temps:
                for entry in temps[name]:
                    if entry.current > 0: return entry.current
        # 2. Fallback to any sensor with positive value
        for name, entries in temps.items():
            for entry in entries:
                if entry.current > 0: return entry.current
        return "N/A"
    except Exception: 
        return "N/A"

def render_resource_monitor():
    """Renders system resource usage with dynamic updates."""
    with st.expander("System Resource Monitor", icon=":material/monitor_heart:", expanded=False):
        monitor_placeholder = st.empty()
        
        def _update_metrics():
            with monitor_placeholder.container():
                c1, c2, c3, c4 = st.columns(4)
                c1.metric("CPU Cores", f"{psutil.cpu_count(logical=True)}")
                c1.metric("CPU Usage", f"{psutil.cpu_percent(interval=0.1)}%")
                
                mem = psutil.virtual_memory()
                c2.metric("System RAM", f"{mem.used / (1024**3):.1f} / {mem.total / (1024**3):.1f} GB")
                
                # Get specific RAM usage for this Python app
                process = psutil.Process(os.getpid())
                app_mem_mb = process.memory_info().rss / (1024**2)
                if app_mem_mb > 1024:
                    c2.metric("App RAM", f"{app_mem_mb/1024:.2f} GB")
                else:
                    c2.metric("App RAM", f"{app_mem_mb:.1f} MB")
                    
                temp = get_cpu_temperature()
                c3.metric("CPU Temp", f"{temp} °C" if temp != "N/A" else "N/A")
                has_nvidia = shutil.which("nvidia-smi") is not None
                c4.metric("GPU Status", "Present" if has_nvidia else "Not Found")

        _update_metrics()
        if st.button("Live Monitor", icon=":material/refresh:"):
            for _ in range(5):
                _update_metrics()
                time.sleep(1)

@st.cache_data(show_spinner=False)
def _get_cached_mhc_stats(json_path_str):
    """Cached helper to prevent reloading massive JSON files. Aggressively utilizes up to 80% RAM for max speed."""
    json_path = Path(json_path_str)
    res_dir = json_path.parent
    
    unique_peptides, alleles, sb_peps, wb_peps = set(), set(), set(), set()
    sb_evts, wb_evts = 0, 0
    import gc
    import psutil
    from concurrent.futures import ThreadPoolExecutor

    # Strategy 1: Fast Parallel extraction from intermediate batch files
    batch_files = sorted(list(res_dir.glob("batch_*.json")))
    if batch_files and len(batch_files) > 1:
        valid_files = [jf for jf in batch_files if jf.name != "netmhc_results.json"]
        
        def _parse_file(jf):
            lp, ls, lw, la = set(), set(), set(), set()
            e_sb, e_wb = 0, 0
            try:
                with open(jf, 'r') as f_in: data = json.load(f_in)
                if isinstance(data, list):
                    for item in data:
                        pep, alll, lvl = item.get('peptide'), item.get('allele'), item.get('level')
                        if pep:
                            lp.add(pep)
                            if lvl == 'SB': 
                                ls.add(pep)
                                e_sb += 1
                            elif lvl == 'WB': 
                                lw.add(pep)
                                e_wb += 1
                        if alll: la.add(alll)
            except Exception: pass
            return lp, ls, lw, la, e_sb, e_wb

        # Max out ThreadPool to aggressively utilize RAM and multiple CPUs
        threads = min(32, (os.cpu_count() or 4) * 2)
        with ThreadPoolExecutor(max_workers=threads) as executor:
            for res in executor.map(_parse_file, valid_files):
                unique_peptides.update(res[0])
                sb_peps.update(res[1])
                wb_peps.update(res[2])
                alleles.update(res[3])
                sb_evts += res[4]
                wb_evts += res[5]
                
                # Stay within 80% RAM boundary dynamically
                if psutil.virtual_memory().percent > 80.0: gc.collect()
                
        return len(unique_peptides), len(alleles), len(sb_peps), len(wb_peps - sb_peps), len(unique_peptides - (sb_peps | wb_peps)), sb_evts, wb_evts

    # Strategy 2: Bulk load the massive netmhc_results.json if memory allows
    try:
        if not json_path.exists(): return None
        file_size = json_path.stat().st_size
        mem = psutil.virtual_memory()
        
        # Less conservative check: Dicts take ~5x file size. Let it run up to 80% RAM.
        if (file_size * 5) < (mem.total * 0.8 - mem.used):
            with open(json_path, 'r') as f:
                data = json.load(f)
                if isinstance(data, list):
                    for item in data:
                        pep, alll, lvl = item.get('peptide'), item.get('allele'), item.get('level')
                        if pep:
                            unique_peptides.add(pep)
                            if lvl == 'SB': 
                                sb_peps.add(pep)
                                sb_evts += 1
                            elif lvl == 'WB': 
                                wb_peps.add(pep)
                                wb_evts += 1
                        if alll: alleles.add(alll)
                del data
                gc.collect()
        else:
            # Chunked line-by-line fallback if absolutely necessary
            with open(json_path, 'r') as f:
                for i, line in enumerate(f):
                    if i % 100000 == 0 and psutil.virtual_memory().percent > 80.0: gc.collect()
                    
                    line = line.strip()
                    if line in ("[", "]", ""): continue
                    if line.endswith(","): line = line[:-1]
                    try:
                        item = json.loads(line)
                        pep, alll, lvl = item.get('peptide'), item.get('allele'), item.get('level')
                        if pep:
                            unique_peptides.add(pep)
                            if lvl == 'SB': 
                                sb_peps.add(pep)
                                sb_evts += 1
                            elif lvl == 'WB': 
                                wb_peps.add(pep)
                                wb_evts += 1
                        if alll: alleles.add(alll)
                    except json.JSONDecodeError: continue
    except (FileNotFoundError, Exception): return None
            
    return len(unique_peptides), len(alleles), len(sb_peps), len(wb_peps - sb_peps), len(unique_peptides - (sb_peps | wb_peps)), sb_evts, wb_evts

def display_netmhc_stats(tool_name, json_path, res_dir, parameters=None):
    """Calculates and displays statistics for NetMHC runs."""
    stats_json_path = res_dir / "netmhc_stats.json"
    
    n_peptides, n_alleles, n_sb, n_wb, n_nb = 0, 0, 0, 0, 0
    n_sb_events, n_wb_events = "N/A", "N/A"
    n_batches, n_parts = "N/A", "N/A"
    n_elapsed = "N/A"
    stats_loaded = False

    # --- PRIORITY 1: Try to load from pre-computed stats file ---
    if stats_json_path.exists():
        try:
            with open(stats_json_path, 'r') as f:
                stats = json.load(f)
            n_peptides = stats.get("n_peptides", 0)
            n_alleles = stats.get("n_alleles", 0)
            n_sb = stats.get("n_sb", 0)
            n_wb = stats.get("n_wb", 0)
            n_nb = stats.get("n_nb", 0)
            n_sb_events = stats.get("n_sb_events", "N/A")
            n_wb_events = stats.get("n_wb_events", "N/A")
            n_batches = stats.get("n_batches", "N/A")
            n_parts = stats.get("n_parts", "N/A")
            n_elapsed = stats.get("elapsed_seconds", "N/A")
            stats_loaded = True
        except (json.JSONDecodeError, FileNotFoundError):
            stats_loaded = False # Will trigger fallback

    # --- PRIORITY 2: Fallback to reading the full JSON (if stats file is missing/corrupt) ---
    if not stats_loaded:
        if not json_path.exists(): return
        cached_stats = _get_cached_mhc_stats(str(json_path))
        if not cached_stats: return
        n_peptides, n_alleles, n_sb, n_wb, n_nb, n_sb_events, n_wb_events = cached_stats

    # Get batch/part info from project metadata if not in stats (older runs)
    if n_batches == "N/A":
        p_data = get_project_metadata(PROJECT_PATH)
        run_inputs = p_data.get(tool_name, {}).get("inputs", {})
        n_batches = run_inputs.get("batches", "N/A")
        n_parts = run_inputs.get("parts_per_batch", "N/A")
        
        if n_batches == "N/A":
            import re
            log_file_name = "NetMHCpan.log" if "ii" not in tool_name.lower() else "NetMHCIIpan.log"
            log_file_path = res_dir / log_file_name
            if log_file_path.exists():
                try:
                    with open(log_file_path, "r") as f:
                        content = f.read()
                        b_match = re.search(r"Total batches:\s*(\d+)", content)
                        if b_match: n_batches = int(b_match.group(1))
                        
                        p_match = re.search(r"Allele chunks:\s*(\d+)", content)
                        if p_match: n_parts = int(p_match.group(1))
                except Exception: pass
            
            if n_batches == "N/A":
                batch_files = [f for f in res_dir.glob("batch_*.fasta") if re.match(r'batch_\d+\.fasta', f.name)]
                n_batches = len(batch_files) if batch_files else "N/A"
                part_files = list(res_dir.glob("batch_1_part*.fasta"))
                if not part_files: part_files = list(res_dir.glob("batch_1_part*.json"))
                n_parts = len(part_files) if part_files else "N/A"
    
    # Calculate percentages
    pct_sb = (n_sb / n_peptides * 100) if n_peptides > 0 else 0.0
    pct_wb = (n_wb / n_peptides * 100) if n_peptides > 0 else 0.0
    pct_nb = (n_nb / n_peptides * 100) if n_peptides > 0 else 0.0

    # Try to fetch elapsed time from logs if not in stats
    if not stats_loaded or n_elapsed == "N/A":
        log_path = res_dir / ("NetMHCpan.log" if "ii" not in tool_name.lower() else "NetMHCIIpan.log")
        if log_path.exists():
            try:
                with open(log_path, "r") as f:
                    t_match = re.search(r"Finished in ([\d\.]+)s", f.read())
                    if t_match: n_elapsed = t_match.group(1)
            except: pass

    st.markdown("---")
    col_head, col_btn = st.columns([6, 1])
    col_head.markdown(ui.section_header("Run Statistics", "ui:chart"), unsafe_allow_html=True)
    if col_btn.button("Recount", key=f"recount_{tool_name}", icon=":material/refresh:"):
        if stats_json_path.exists():
            stats_json_path.unlink()
        safe_rerun()

    with st.container():
        st.caption("**Input & Execution Summary**")
        if n_elapsed != "N/A":
            st.caption(f"**Elapsed time:** `{n_elapsed} seconds`")
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Peptides", n_peptides, help="Unique Sequences")
        k2.metric("Alleles", n_alleles, help="Target MHCs")
        k3.metric("Batches", n_batches, help="Seq Chunks")
        k4.metric("Parts per Batch", n_parts, help="Allele Chunks")

    with st.container():
        st.caption("**Unique Peptide Predictions**")
        r1, r2, r3 = st.columns(3)
        r1.metric("Strong Binders (Peptides)", n_sb, f"{pct_sb:.1f}%", delta_color="normal", help="Number of UNIQUE peptides that are Strong Binders to at least 1 allele")
        r2.metric("Weak Binders (Peptides)", n_wb, f"{pct_wb:.1f}%", delta_color="inverse")
        r3.metric("Non-Binders (Peptides)", n_nb, f"{pct_nb:.1f}%", delta_color="off")
        
    if n_sb_events != "N/A":
        with st.container():
            st.caption("**Total Binding Events**")
            e1, e2, _ = st.columns(3)
            e1.metric("Strong Binding Events", n_sb_events, help="Total number of Strong Binder hits across all alleles")
            e2.metric("Weak Binding Events", n_wb_events)
    
    # Update Project Data
    config.update_project_metadata(
        PROJECT_PATH,
        tool_name,
        inputs={
            "batches": n_batches, 
            "parts_per_batch": n_parts, 
            "n_peptides": n_peptides, 
            "n_alleles": n_alleles
        },
        outputs={
            "strong_binders": n_sb, 
            "weak_binders": n_wb, 
            "non_binders": n_nb
        },
        parameters={**(parameters or {}), "elapsed_seconds": n_elapsed}
    )

# Load CSS
ui_logic.load_css(config.APP_DIR / "css/styles.css")

# --- Institute Logo Setup ---
# Use absolute path relative to this script to ensure we find the logo
resources_path = Path(__file__).resolve().parent.parent / "resources"
logo_path = resources_path / "logo.png"
iel_path = resources_path / "iel.png"
cxbl_path = resources_path / "cxbl.png"

logo_html = ""
if logo_path.exists():
    with open(logo_path, "rb") as f:
        enc = base64.b64encode(f.read()).decode()
    logo_html = f'<img src="data:image/png;base64,{enc}" class="institute-logo">'

iel_html = ""
if iel_path.exists():
    with open(iel_path, "rb") as f:
        enc = base64.b64encode(f.read()).decode()
    iel_html = f'<img src="data:image/png;base64,{enc}" class="right-logo">'

cxbl_html = ""
if cxbl_path.exists():
    with open(cxbl_path, "rb") as f:
        enc = base64.b64encode(f.read()).decode()
    cxbl_html = f'<img src="data:image/png;base64,{enc}" class="right-logo">'

st.markdown(f'''
<div class="main-header">
    {logo_html}
    <div class="header-text-container">
        <span class="IEL-logo">VEDA</span>
        <h1>Vaccine Epitope Discovery & Analysis</h1>
    </div>
    <div class="right-logo-container">
        {iel_html}
        {cxbl_html}
    </div>
</div>
''', unsafe_allow_html=True)

# --- Custom Sidebar CSS ---
st.markdown("""
<style>
    /* Logo Styling */
    .institute-logo {
        /* A flex item, not an absolutely positioned one: the banner is a
           three-column row (logo | text | logos) so the title can never be
           pushed under a logo, whatever the window width. */
        width: clamp(68px, 7vw, 128px);
        height: clamp(68px, 7vw, 128px);
        flex: 0 0 auto;
        object-fit: contain;
        padding: 3px;
        background-color: rgba(255,255,255,1.0);
        border-radius: 50%;
        box-shadow: 0 4px 15px rgba(0,0,0,0.5);
        z-index: 2;
    }

    /* Right Logos Styling */
    .right-logo-container {
        display: flex;
        align-items: center;
        flex: 0 0 auto;
        gap: clamp(8px, 1.2vw, 20px);
        z-index: 2;
    }
    .right-logo {
        width: clamp(58px, 6.2vw, 115px);
        height: clamp(58px, 6.2vw, 115px);
        object-fit: fill;
        background-color: rgba(255,255,255,0.1);
        border-radius: 12px; /* Square with rounded corners */
        box-shadow: 0 4px 10px rgba(0,0,0,0.2);
    }

    /* Main Banner Container */
    .main-header {
        position: relative;
        background: linear-gradient(135deg, #00acc1 0%, #00796b 100%); /* Deeper Teal Gradient */
        min-height: 180px;
        border-radius: 15px;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: clamp(10px, 1.5vw, 28px);
        padding: 16px clamp(14px, 1.8vw, 30px);
        box-sizing: border-box;
        box-shadow: 0 10px 25px rgba(0, 121, 107, 0.3); /* Colored shadow match */
        overflow: hidden;
        margin-bottom: 2rem;
    }
    
    /* Background Pattern (Optional Aesthetic) */
    .main-header::before {
        content: "";
        position: absolute;
        top: 0; left: 0; right: 0; bottom: 0;
        background-image: radial-gradient(circle at 20% 50%, rgba(255,255,255,0.1) 2px, transparent 2px),
                          radial-gradient(circle at 80% 30%, rgba(255,255,255,0.1) 2px, transparent 2px);
        background-size: 40px 40px;
        opacity: 0.6;
    }

    /* Text Container */
    .header-text-container {
        /* No negative margin: it only centred the text at one window width,
           and below ~1600px it dragged the title off the left edge and under
           the right-hand logos. Flex centres it at every width instead. */
        text-align: center;
        z-index: 1;
        flex: 1 1 auto;
        min-width: 0;
    }

    /* VEDA Text (Fixed Color) */
    .IEL-logo {
        font-family: 'Orbitron';
        font-size: clamp(1.6rem, 2.6vw, 3rem);
        font-weight: 950;
        letter-spacing: 6px;
        color: #ffffff !important;
        background: none !important; 
        -webkit-text-fill-color: rgba(255,255,255,0.95) !important;
        text-shadow: 0 4px 12px rgba(0,0,0,0.4);
        display: block;
        line-height: 1;
        margin-bottom: 5px;
    }

    /* Full Title (Increased Size) */
    .main-header h1 {
        font-family: 'Lato';
        font-size: clamp(0.95rem, 2.1vw, 2.5rem) !important; /* scales down with the window */
        font-weight: 500; /* Lighter weight for elegance */
        color: #e0f2f1 !important; /* Soft white */
        margin: 5;
        padding: 0;
        letter-spacing: 1px;
        text-shadow: 0 2px 4px rgba(0,0,0,0.2);
        text-transform: uppercase;
        overflow-wrap: normal;   /* wrap between words, never inside one */
    }

    /* Narrow windows: stack the banner instead of squeezing three columns. */
    @media (max-width: 900px) {
        .main-header {
            flex-direction: column;
            justify-content: center;
            gap: 10px;
            padding: 18px 14px;
        }
        .header-text-container { width: 100%; }
    }

    /* Sidebar styling */
    [data-testid="stSidebar"] {
        background: 
            radial-gradient(circle at top left, #e0f7fa, transparent 50%),
            radial-gradient(circle at bottom right, #e0f2f1, transparent 50%),
            #ffffff;
        border-right: 1px solid rgba(0, 172, 193, 0.2);
    }
    
    /* Radio Button Styling (Cards) */
    [data-testid="stSidebar"] .stRadio > div[role="radiogroup"] > label {
        background: #ffffff;
        padding: 10px 15px;
        border-radius: 8px;
        border: 1px solid #e2e8f0;
        margin-bottom: 6px;
        transition: all 0.2s ease;
        box-shadow: 0 1px 2px rgba(0,0,0,0.05);
        color: #475569;
        width: 100%;
        box-sizing: border-box;
        display: flex;
    }
    
    /* Hover Effect */
    [data-testid="stSidebar"] .stRadio > div[role="radiogroup"] > label:hover {
        border-color: #3b82f6;
        background: #eff6ff;
        color: #1d4ed8;
        transform: translateX(4px);
    }
    
    /* Active Selection Highlight */
    [data-testid="stSidebar"] .stRadio > div[role="radiogroup"] > label:has(input:checked) {
        background-color: #eff6ff;
        border-color: #3b82f6;
        color: #1d4ed8;
        font-weight: 600;
        box-shadow: 0 4px 6px -1px rgba(59, 130, 246, 0.1);
    }
    
    /* Sidebar Header */
    .sidebar-logo {
        font-size: 1.5rem;
        font-weight: 800;
        background: -webkit-linear-gradient(135deg, #00acc1 0%, #00796b 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        margin-bottom: 1rem;
        text-align: center;
        padding-bottom: 1rem;
        border-bottom: 1px solid #e2e8f0;
    }

    /* Reduce Streamlit Toolbar Height */
    header[data-testid="stHeader"] {
        height: 0px !important;
    }
    
    [data-testid="stToolbar"] {
        height: 40px !important;
        min-height: 40px !important;
        background-color: rgba(255, 255, 255, 0.2) !important;
    }
</style>
""", unsafe_allow_html=True)

# The shared theme: cards, buttons, sidebar chrome, home page. Injected after
# the banner block above so its rules win where the two overlap.
st.markdown(ui.theme_css(), unsafe_allow_html=True)

# -----------------------------
# Session State Initialization
# -----------------------------
if 'protein_df' not in st.session_state:
    st.session_state['protein_df'] = None
if 'filtered_df' not in st.session_state:
    st.session_state['filtered_df'] = None
if 'fetch_failed_ids' not in st.session_state:
    st.session_state['fetch_failed_ids'] = []
if 'pipeline_step_radio' not in st.session_state:
    st.session_state['pipeline_step_radio'] = "1. Upload & Filter"
if 'peptide_count' not in st.session_state:
    st.session_state['peptide_count'] = 0
if 'is_fetching' not in st.session_state:
    st.session_state['is_fetching'] = False
if 'fetch_progress_idx' not in st.session_state:
    st.session_state['fetch_progress_idx'] = 0
if 'fetched_seq_cache' not in st.session_state:
    st.session_state['fetched_seq_cache'] = {}
if 'is_refetching' not in st.session_state:
    st.session_state['is_refetching'] = False
if 'refetch_seq_cache' not in st.session_state:
    st.session_state['refetch_seq_cache'] = {}

# Session restore and the open project
# -----------------------------
def _restore_session():
    """Work out which project this page view is for.

    Streamlit keeps session state per websocket connection, and a browser
    refresh opens a new one -- so a reload dropped the open project and
    bounced the user back to the chooser, mid-run. Two things prevent that:

      * every navigation writes the project and step into the URL, so a
        refresh carries them and the page comes back exactly as it was. It
        also makes a step linkable, which Streamlit otherwise has no way to
        do: no bookmark, no message to a colleague, no screenshot script.

      * failing that -- a bare http://localhost:8501 typed fresh -- the
        registry's `last_active` reopens the project that was in progress.
        `?view=home` suppresses it, so Home is still reachable.

    The URL is applied once per distinct parameter set. After that the
    sidebar owns the current step, or every rerun would snap back.
    """
    try:
        params = st.query_params
    except Exception:
        params = {}

    pid = params.get("p")
    view = params.get("view")
    step = params.get("step")

    if pid or view:
        token = f"{view or ''}|{pid or ''}|{step or ''}"
        if st.session_state.get("_veda_link") != token:
            st.session_state["_veda_link"] = token
            if view == "home" and not pid:
                projects_mod.go_home()
                return
            rec = projects_mod.get(projects_mod.app_state(), pid)
            if rec is not None:
                projects_mod.open_project(
                    rec, step if step in projects_mod.STEP_LABELS else None)
                return

    # Nothing in the URL and nothing open yet: resume where the user was.
    if (not view and projects_mod.active_record() is None
            and not st.session_state.get("_veda_restored")):
        st.session_state["_veda_restored"] = True
        registry = projects_mod.app_state()
        last = registry.get("last_active")
        rec = projects_mod.get(registry, last) if last else None
        if rec is not None and rec.get("status") != "archived":
            projects_mod.open_project(rec)


def _sync_url():
    """Keep the address bar in step with where the user is.

    Written after the page has been decided, not before, so it records the
    result of this run rather than racing it.
    """
    try:
        if projects_mod.current_view() == "pipeline":
            rec = projects_mod.active_record()
            if rec is not None:
                st.query_params.from_dict({
                    "p": rec["id"],
                    "step": st.session_state.get("pipeline_step_radio",
                                                 "1. Upload & Filter"),
                })
                return
        st.query_params.from_dict({"view": "home"})
    except Exception:
        pass


_restore_session()

VIEW = projects_mod.current_view()
ACTIVE = projects_mod.active_record()

# Where the app reads and writes: the open project's own folder, wherever the
# user put it. Resolved on every rerun because Streamlit re-executes the whole
# script, and falls back to the install's data/ when nothing is open.
PROJECT_PATH = projects_mod.active_dir()

# Hold the project while it is open, and notice if another tab holds it. The
# heartbeat is refreshed on each rerun; a lock with no heartbeat for three
# minutes is treated as abandoned.
LOCK_CLASH = None
if ACTIVE is not None and PROJECT_PATH.is_dir():
    LOCK_CLASH = projects_mod.held_elsewhere(PROJECT_PATH, projects_mod.session_id())
    projects_mod.acquire_lock(PROJECT_PATH, projects_mod.session_id())

# Only on a step page: on the home page the chooser should be the first thing
# on screen, not a collapsed panel of CPU gauges.
if VIEW == "pipeline":
    render_resource_monitor()


# Open the activity log and record what this machine looks like. Streamlit
# re-executes this script on every interaction, so init_session is idempotent;
# it returns the existing session rather than starting a new one.
veda_log.init_session(source="streamlit")

UPLOAD_DIR = PROJECT_PATH
INTERMEDIATE_DIR = PROJECT_PATH
RESULTS_DIR = PROJECT_PATH
PROJECT_CONFIG = PROJECT_PATH / "project_config.json"
PROJECT_DATA = PROJECT_PATH / "project_data.json"

# --- Standardized Background Execution ---
def launch_background_worker(status_file, stop_signal_file, func, *args, **kwargs):
    """Standardized background worker launcher.

    The status file carries this server's PID ("running:<pid>"), not a bare
    "running". Without it a run interrupted by a crash or a restart leaves
    "running" on disk forever, and the step then renders its in-progress
    branch -- which has no Run button and reruns every two seconds -- with no
    way out but deleting the file by hand. The two MHC steps already solved
    this for themselves; worker_status() below applies the same rule to every
    step that goes through this launcher.

    Every outcome is also recorded through veda_log, including the exception
    path. That used to print to the server's stdout and nowhere else, so a
    step could report failure with no reason recoverable from disk.
    """
    # Every step goes through here, so this is the one place a space check
    # covers all twelve. It warns and continues rather than blocking: only
    # the user knows whether the step about to run needs the room.
    _space = projects_mod.space_warning(PROJECT_PATH)
    if _space:
        st.warning(_space, icon="\U0001F4BE")
        veda_log.warn("disk", "low_space", path=str(PROJECT_PATH),
                      message=_space)

    status_file.parent.mkdir(parents=True, exist_ok=True)
    with open(status_file, "w") as f: f.write(f"running:{os.getpid()}")
    if stop_signal_file.exists(): stop_signal_file.unlink()

    step_name = getattr(func, "__name__", str(func))
    veda_log.step_start(step_name, args=[str(a) for a in args], params=kwargs)

    def bg_wrapper():
        start_t = time.time()
        success = False
        failure = None
        try:
            success = func(*args, **kwargs)
        except Exception as e:
            failure = e
            print(f"Error in background worker: {e}")
            traceback.print_exc()
            veda_log.exception("step", "crash", e, step=step_name)

        elapsed = time.time() - start_t
        if stop_signal_file.exists():
            with open(status_file, "w") as f: f.write("stopped")
            veda_log.step_stopped(step_name, elapsed)
        else:
            if success:
                with open(status_file, "w") as f: f.write(f"completed:{elapsed:.2f}")
                veda_log.step_end(step_name, True, elapsed)
            else:
                with open(status_file, "w") as f: f.write("failed")
                veda_log.step_end(step_name, False, elapsed,
                                  reason="exception" if failure else "returned False")

    import threading
    t = threading.Thread(target=bg_wrapper)
    t.start()


def safe_upload_path(upload_dir, filename):
    """Resolve an uploaded file's name to a path that cannot leave upload_dir.

    The name of an uploaded file is supplied by whoever made the request, not
    by the browser's file picker: Streamlit takes it straight from the
    multipart body (web/server/upload_file_request_handler.py) and applies only
    an extension check, which rejects a null byte and a wrong suffix but not a
    path. Two consequences, both verified against this Streamlit build:

      "../../../../tmp/x.fasta"  ->  escapes upload_dir
      "/etc/cron.d/x.fasta"      ->  ignores upload_dir entirely, because
                                     Path("/a") / "/b" is "/b"

    So the name is reduced to its basename and the result is then checked to
    be inside upload_dir before anything is written. Returns None for a name
    with no usable basename (".", "..", "" or a bare directory).
    """
    import posixpath
    raw = str(filename or "")
    # Both separators: a name coming off the wire is not bound to this OS.
    base = raw.replace("\\", "/")
    base = posixpath.basename(posixpath.normpath(base))
    if base in ("", ".", "..", "/"):
        return None

    upload_dir = Path(upload_dir)
    candidate = (upload_dir / base).resolve()
    try:
        candidate.relative_to(upload_dir.resolve())
    except ValueError:
        # normpath+basename should make this unreachable; refuse rather than
        # trust that reasoning if the platform disagrees.
        return None
    return upload_dir / base


def render_log_viewer(log_file, *, running=False, failed=False,
                      title="Live Logs", tail_lines=50):
    """Render the tail of a tool's log file.

    Every step used to show its log only inside the `if is_running:` branch,
    which ends in a rerun -- so the moment a run finished, or failed, the
    viewer disappeared. That is exactly when a user who has just been told
    "Check logs" needs it, and the only remaining way to read the file was a
    terminal. Render it whenever the log exists instead, opened by default
    only when there is something to watch or something to explain.
    """
    if log_file is None:
        return
    log_file = Path(log_file)
    if not log_file.exists():
        return
    with st.expander(title if running else "Run log", icon=":material/description:", expanded=(running or failed)):
        try:
            with open(log_file, "r", errors="replace") as f:
                lines = f.readlines()[-tail_lines:]
            st.code("".join(lines) if lines else "(log file is empty)")
        except OSError as exc:
            st.caption(f"Could not read {log_file.name}: {exc}")


def worker_status(status_file):
    """Read a launcher-written status file, treating another server's run as stale.

    Returns (status, is_running). A "running:<pid>" whose PID is not this
    process came from a server that is gone, so the run cannot still be in
    progress: report it as "stale" and let the caller reset, rather than
    rendering an in-progress view that can never complete.

    Accepts the older bare "running" too, so a status file written before this
    change is treated as stale rather than crashing the step.
    """
    if not status_file.exists():
        return "idle", False
    try:
        content = status_file.read_text().strip()
    except OSError:
        return "idle", False

    if content.startswith("running"):
        parts = content.split(":")
        if len(parts) >= 2:
            try:
                if int(parts[1]) == os.getpid():
                    return "running", True
            except ValueError:
                pass
        # Another server's run, or a pre-PID status file. Heal it here rather
        # than requiring a recovery branch in all nine steps: rewriting it to
        # "stopped" makes the step fall through to its normal idle view, which
        # offers the Run button. Returning "stale" lets a step say so if it
        # wants to, and no step currently needs to.
        try:
            status_file.write_text("stopped")
        except OSError:
            pass
        veda_log.warn("step", "stale_reset", status_file=str(status_file),
                      found=content)
        return "stale", False
    return content, False

def split_fasta_batches(input_fasta, output_dir, batch_size=90):
    """Splits a FASTA file into batches."""
    output_dir.mkdir(parents=True, exist_ok=True)
    
    batch_files = []
    with open(input_fasta, 'r') as f:
        batch_idx = 1
        curr_batch_count = 0
        curr_file = None
        curr_id = None
        curr_seq = []
        
        def write_seq(pid, seq_list):
            nonlocal curr_batch_count, batch_idx, curr_file
            if curr_batch_count == 0:
                b_file = output_dir / f"batch_{batch_idx}.fasta"
                curr_file = open(b_file, 'w')
                batch_files.append(b_file)
            curr_file.write(f"{pid}\n{''.join(seq_list)}\n")
            curr_batch_count += 1
            if curr_batch_count >= batch_size:
                curr_file.close()
                curr_file = None
                curr_batch_count = 0
                batch_idx += 1

        for line in f:
            line = line.strip()
            if not line: continue
            if line.startswith(">"):
                if curr_id: write_seq(curr_id, curr_seq)
                curr_id = line
                curr_seq = []
            else:
                curr_seq.append(line)
        if curr_id: write_seq(curr_id, curr_seq)
        if curr_file and not curr_file.closed: curr_file.close()

    return batch_files

def filter_fasta_by_length(input_path, output_dir, min_len=None, max_len=None):
    """Filters FASTA file for sequences within length range."""
    try:
        input_path = Path(input_path)
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / "input_filtered.fasta"
        
        valid_count = 0
        total_count = 0
        
        with open(input_path, 'r') as f_in, open(output_path, 'w') as f_out:
            header = None
            seq = []
            
            def process_entry(h, s):
                nonlocal valid_count, total_count
                if not h: return
                total_count += 1
                s_str = "".join(s).strip().replace("*", "").upper()
                length = len(s_str)
                
                if min_len is not None and length < min_len: return
                if max_len is not None and length > max_len: return
                
                f_out.write(f">{h}\n{s_str}\n")
                valid_count += 1

            for line in f_in:
                line = line.strip()
                if not line: continue
                if line.startswith(">"):
                    if header: process_entry(header, seq)
                    header = line[1:]
                    seq = []
                else: seq.append(line)
            if header: process_entry(header, seq)
                
        return output_path, valid_count, total_count
    except Exception as e:
        st.error(f"Error preparing input file: {e}")
        return None, 0, 0

@st.cache_data(ttl=30, show_spinner=False)
def deeptmhmm_local_readiness():
    """Can DeepTMHMM run locally on this machine, and is the image already here?

    Advisory: it decides what the step tells the user, never whether the run is
    allowed. The worker re-checks Docker itself and fails with its own message,
    so a wrong answer here costs a misleading caption and nothing more.

    Returns (docker_ok, reason, image_present, image_size).
    """
    if not shutil.which("docker"):
        return False, "No 'docker' binary on PATH.", False, None
    try:
        probe = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"],
                               capture_output=True, text=True, timeout=15)
    except Exception as e:
        return False, f"Could not run docker: {e}", False, None
    if probe.returncode != 0:
        detail = (probe.stderr or "").strip().splitlines()
        return False, (detail[-1][:200] if detail else "Docker daemon not reachable."), False, None

    image_present, image_size = False, None
    try:
        # Repository, not tag: biolib tags the image with a version UUID that
        # changes whenever DTU republishes the app.
        imgs = subprocess.run(
            ["docker", "images", "--format", "{{.Repository}}\t{{.Size}}",
             config.TMHMM_LOCAL_IMAGE_PREFIX],
            capture_output=True, text=True, timeout=15
        )
        for line in (imgs.stdout or "").strip().splitlines():
            if line.strip():
                image_present = True
                parts = line.split("\t")
                image_size = parts[1] if len(parts) > 1 else None
                break
    except Exception:
        pass

    return True, f"Docker {probe.stdout.strip()}", image_present, image_size

def run_batched_mhc(tool_name, input_fasta, output_dir, alleles, species="human", batch_size=90, threads=4, length=9):
    """Runs MHC prediction in batches to save RAM."""
    start_t = time.time()
    # This used to set NMHOME, NETMHCpan/NETMHCIIpan, OMP_NUM_THREADS,
    # MKL_NUM_THREADS and TMPDIR on os.environ -- process-wide state in a
    # function that two steps can be inside at once. Running class I and
    # class II together left whichever started second pointing both tools at
    # its own NMHOME, so the other one read the wrong data directory.
    #
    # None of it was needed: netmhc_worker.run() builds its own env for each
    # subprocess, deriving NMHOME and the tool variables from the tool path
    # it is given, forcing TMPDIR, and pinning OMP/MKL to 1 per process
    # because the parallelism here is one process per allele chunk. The
    # threads argument reaches the worker as max_jobs, below.
    batches = split_fasta_batches(input_fasta, output_dir, batch_size)
    log_file = output_dir / f"{tool_name}.log"
    status_file = output_dir / "status.txt"
    stop_file = output_dir / "STOP"
    total_batches = len(batches)

    # Chunk alleles to prevent command line overflow (limit ~20 per call)
    ALLELE_LIMIT = 20
    allele_chunks = [alleles[i:i + ALLELE_LIMIT] for i in range(0, len(alleles), ALLELE_LIMIT)]
    if not allele_chunks: allele_chunks = [[]]
    
    with open(status_file, "w") as f: f.write(f"running:{os.getpid()}:0:{total_batches}:{len(allele_chunks)}")
    
    with open(log_file, "w") as f:
        f.write(f"Starting batched {tool_name} (Batch Size: {batch_size}, Threads: {threads})\n")
        f.write(f"Total batches: {len(batches)}\n")
        f.write(f"Allele chunks: {len(allele_chunks)} (Total alleles: {len(alleles)})\n")

    tool_key = "netmhciipan" if "ii" in tool_name.lower() else "netmhcpan"

    for i, b_file in enumerate(batches):
        if stop_file.exists():
            with open(log_file, "a") as f: f.write(f"\n!!! Process Stopped by User at Batch {i+1}\n")
            with open(status_file, "w") as f: f.write("stopped")
            try: stop_file.unlink(); 
            except OSError: pass
            return False

        # Iterate over allele chunks
        for chunk_idx, allele_chunk in enumerate(allele_chunks):
            part_suffix = f" [Part {chunk_idx+1}/{len(allele_chunks)}]" if len(allele_chunks) > 1 else ""
            
            current_fasta = b_file
            is_temp_file = False
            
            if len(allele_chunks) > 1:
                # Define the part filename
                current_fasta = b_file.parent / f"{b_file.stem}_part{chunk_idx}{b_file.suffix}"

            # --- RESUME LOGIC: Check if output exists ---
            check_stem = current_fasta.stem
            expected_json = output_dir / f"{check_stem}.json"

            if expected_json.exists():
                with open(log_file, "a") as f: 
                    f.write(f"[SKIP] Batch {i+1}{part_suffix}: Results exist ({expected_json.name}).\n")
                # Update status so progress bar reflects this batch is 'done'
                with open(status_file, "w") as f: f.write(f"running:{os.getpid()}:{i+1}:{total_batches}:{len(allele_chunks)}")
                continue
            # --------------------------------------------

            if len(allele_chunks) > 1:
                # Create the temporary part file only if we are actually running
                if not current_fasta.exists():
                    shutil.copy(b_file, current_fasta)
                is_temp_file = True

            try:
                success = pipeline.run_mhc(fasta_file=current_fasta, tool=tool_key, species=species, alleles=allele_chunk, max_jobs=threads, log_file=log_file, length=length)
                if not success:
                    with open(log_file, "a") as f: 
                        f.write(f"!!! Batch {i+1}{part_suffix} Failed: NetMHC tool returned an error or empty output.\n")
            except Exception as e:
                err_msg = str(e)
                with open(log_file, "a") as f: 
                    f.write(f"!!! Batch {i+1}{part_suffix} Failed: {err_msg}\n")
                    
                    # Enhanced Error Diagnostics
                    if "interpreter shutdown" in err_msg:
                        f.write("\n[DIAGNOSIS] Interpreter shutdown\n")
                        f.write("The background worker thread was terminated. This usually occurs if the application restarts while a job is initializing.\n")
                        f.write("-> ACTION: Please restart the run. If persistent, try reducing threads.\n")
                        # Mark as stopped so UI doesn't hang
                        with open(status_file, "w") as sf: sf.write("stopped")
                        return False
                    elif "No match" in err_msg or "not found" in err_msg:
                        f.write("\n[DIAGNOSIS] Binary not found\n")
                        f.write(f"The system could not locate the executable for {tool_name}.\n")
                        f.write("-> ACTION: Verify the paths in 'src/config.py' match your installation.\n")
                    elif "Permission denied" in err_msg:
                        f.write("\n[DIAGNOSIS] Permission denied\n")
                        f.write("The tool binary is not executable.\n")
                        f.write(f"-> ACTION: Run 'chmod +x' on the {tool_name} binary.\n")
                    else:
                        f.write(f"\n[DIAGNOSIS] Unknown error: {err_msg}\n")
            finally:
                if is_temp_file and current_fasta.exists():
                    current_fasta.unlink()
        
        # Update status with progress
        with open(status_file, "w") as f: f.write(f"running:{os.getpid()}:{i+1}:{total_batches}:{len(allele_chunks)}")
        
        import gc
        gc.collect()
        time.sleep(1)

    # Concatenate Results, Generate Stats, and Cleanup
    with open(log_file, "a") as f: f.write("\nFinalizing results...\n")
    
    glob_pattern = "batch_*_part*.json"
    json_files = sorted(list(output_dir.glob(glob_pattern)))
    if not json_files:
        glob_pattern = "batch_*.json"
        json_files = sorted(list(output_dir.glob(glob_pattern)))

    if not json_files:
        with open(log_file, "a") as f: f.write("[FAILED] No valid JSON results were generated. All batches failed.\n")
        with open(status_file, "w") as f: f.write("stopped")
        return False

    if json_files:
        final_json_path = output_dir / "netmhc_results.json"
        stats_json_path = output_dir / "netmhc_stats.json"
        
        unique_peptides, alleles, sb_peps, wb_peps = set(), set(), set(), set()
        total_json_files = len(json_files)

        # 1. Parallel Stats Extraction (High RAM & CPU Utilization)
        def _extract_stats(file_path):
            lp, ls, lw, la = set(), set(), set(), set()
            e_sb, e_wb = 0, 0
            try:
                with open(file_path, 'r') as f_in:
                    data = json.load(f_in)
                if isinstance(data, list):
                    for item in data:
                        p, a, l = item.get('peptide'), item.get('allele'), item.get('level')
                        if p:
                            lp.add(p)
                            if l == 'SB': 
                                ls.add(p)
                                e_sb += 1
                            elif l == 'WB': 
                                lw.add(p)
                                e_wb += 1
                        if a: la.add(a)
            except Exception: pass
            return lp, ls, lw, la, e_sb, e_wb

        with open(log_file, "a") as f: f.write("Extracting statistics in parallel...\n")
        total_sb_events, total_wb_events = 0, 0
        with ThreadPoolExecutor(max_workers=min(32, threads * 2)) as executor:
            futures = [executor.submit(_extract_stats, jf) for jf in json_files]
            for idx, future in enumerate(futures):
                if idx % 10 == 0:
                    with open(status_file, "w") as f: f.write(f"finalizing:{os.getpid()}:{idx}:{total_json_files}")
                
                res = future.result()
                unique_peptides.update(res[0])
                sb_peps.update(res[1])
                wb_peps.update(res[2])
                alleles.update(res[3])
                total_sb_events += res[4]
                total_wb_events += res[5]
                
                if psutil.virtual_memory().percent > 80.0:
                    import gc; gc.collect()

        with open(status_file, "w") as f: f.write(f"finalizing:{os.getpid()}:{total_json_files}:{total_json_files}")

        n_peptides = len(unique_peptides)
        stats_data = {
            "n_peptides": n_peptides, "n_alleles": len(alleles), "n_sb": len(sb_peps),
            "n_wb": len(wb_peps - sb_peps), "n_nb": n_peptides - len(sb_peps | wb_peps),
            "n_sb_events": total_sb_events, "n_wb_events": total_wb_events,
            "n_batches": total_batches, "n_parts": len(allele_chunks)
        }
        with open(stats_json_path, "w") as f_stats:
            json.dump(stats_data, f_stats, indent=4)
        with open(log_file, "a") as f: f.write(f"[OK] Stats summary saved to {stats_json_path.name}\n")

        # 2. Fast I/O String Concatenation
        with open(log_file, "a") as f: f.write("Concatenating files natively...\n")
        with open(final_json_path, "w") as f_out:
            f_out.write("[\n")
            is_first_item = True
            for jf in json_files:
                try:
                    with open(jf, 'r') as f_in:
                        content = f_in.read().strip()
                    if content.startswith("["): content = content[1:]
                    if content.endswith("]"): content = content[:-1]
                    content = content.strip()
                    if not content: continue
                    
                    if not is_first_item:
                        f_out.write(",\n")
                    f_out.write(content)
                    is_first_item = False
                except Exception as e:
                    with open(log_file, "a") as f: f.write(f"  - Warning: Could not concatenate {jf.name}: {e}\n")
            f_out.write("\n]\n")

        # Combine TXT files natively as well
        final_txt_path = output_dir / "netmhc_out.txt"
        txt_files = [jf.with_suffix('.txt') for jf in json_files if jf.with_suffix('.txt').exists()]
        if txt_files:
            with open(final_txt_path, "w") as f_txt_out:
                for tf in txt_files:
                    try:
                        with open(tf, 'r') as f_in:
                            f_txt_out.write(f_in.read())
                            f_txt_out.write("\n")
                    except Exception as e:
                        with open(log_file, "a") as f: f.write(f"  - Warning: Could not concatenate {tf.name}: {e}\n")

        # 3. Cleanup of intermediate files
        with open(log_file, "a") as f: f.write("Cleaning up intermediate files...\n")
        files_to_keep = {f"{tool_name}.log", "status.txt", "netmhc_results.json", "netmhc_stats.json", "netmhc_out.txt"}
        for item in output_dir.iterdir():
            if item.is_file() and item.name not in files_to_keep:
                try: item.unlink()
                except OSError as e:
                    with open(log_file, "a") as f: f.write(f"  - Warning: Could not delete {item.name}: {e}\n")
        with open(log_file, "a") as f: f.write("Cleanup complete.\n")

    elapsed_total = time.time() - start_t
    with open(log_file, "a") as f: f.write(f"\n[OK] Finished in {elapsed_total:.2f}s\n")
    with open(log_file, "a") as f: f.write("Batch processing complete.\n")
    with open(status_file, "w") as f: f.write("completed")
    return True

def build_peptide_protein_index(wanted=None):
    """Project-scoped wrapper around proteins.build_peptide_protein_index.

    Supplies this project's peptide.fasta and, when project_config.json records
    one, the uploaded FragPipe workbook with the same species keywords step 1
    filtered on -- so gene and description come from exactly the rows the run
    was built from.
    """
    workbook, keywords = None, None
    try:
        if PROJECT_CONFIG.exists():
            with open(PROJECT_CONFIG, "r") as f:
                cfg = json.load(f)
            src = safe_upload_path(UPLOAD_DIR, cfg.get("uploaded_filename", ""))
            if src and src.exists() and src.suffix.lower() in (".xlsx", ".xls"):
                workbook = src
                keywords = cfg.get("selected_organisms_keywords", [])
    except Exception:
        pass
    return proteins.build_peptide_protein_index(
        PROJECT_PATH / "peptide.fasta", workbook=workbook,
        keywords=keywords, wanted=wanted)


def generate_mhc_filtered_sets(binding_types, mhc_tools, use_promiscuity, promiscuity_threshold):
    """
    Parses NetMHC(II)pan JSON results to generate separate SB, WB, and NB
    peptide and protein FASTA files based on binding strength and promiscuity.
    """
    st.info("Parsing MHC results... This may take a moment for large datasets.")
    
    # Data structure to hold all peptide information
    # peptide_seq -> {'levels': {'SB', 'WB'}, 'alleles': {'HLA-A...', 'HLA-B...'}}
    peptide_data = {}

    # 1. Load data from JSONs
    for tool in mhc_tools:
        # "NetMHCIIpan" contains "pan" just as "NetMHCpan" does, so a test on
        # "pan" sent both tools to the class I directory: picking NetMHCIIpan
        # silently built class II binder sets out of class I predictions. The
        # class is what distinguishes them, so test for the II.
        tool_key = "netmhciipan" if "ii" in tool.lower() else "netmhcpan"
        json_path = INTERMEDIATE_DIR / tool_key / "netmhc_results.json"
        if not json_path.exists():
            st.warning(f"Results for {tool} not found. Skipping.")
            continue
        
        try:
            with open(json_path, 'r') as f:
                results = json.load(f)
            
            for res in results:
                pep, lvl, allele = res.get('peptide'), res.get('level'), res.get('allele')
                if not pep: continue
                
                if pep not in peptide_data:
                    peptide_data[pep] = {'SB_alleles': set(), 'WB_alleles': set(), 'NB_alleles': set()}

                if lvl == 'SB':
                    peptide_data[pep]['SB_alleles'].add(allele)
                elif lvl == 'WB':
                    peptide_data[pep]['WB_alleles'].add(allele)
                else:
                    peptide_data[pep]['NB_alleles'].add(allele)
        except Exception as e:
            st.error(f"Failed to load or parse {json_path.name}: {e}")
            return False

    if not peptide_data:
        st.error("No peptide data could be loaded from the selected MHC results.")
        return False

    # 2. Filter peptides based on user criteria
    sb_peps, wb_peps, nb_peps = set(), set(), set()

    for pep, data in peptide_data.items():
        sb_count = len(data['SB_alleles'])
        wb_count = len(data['WB_alleles'])
        nb_count = len(data['NB_alleles'])
        
        if use_promiscuity:
            if 'Strong Binders (SB)' in binding_types and sb_count >= promiscuity_threshold: sb_peps.add(pep)
            if 'Weak Binders (WB)' in binding_types and wb_count >= promiscuity_threshold: wb_peps.add(pep)
            if 'Non-Binders (NB)' in binding_types and nb_count >= promiscuity_threshold: nb_peps.add(pep)
        else:
            if 'Strong Binders (SB)' in binding_types and sb_count > 0: sb_peps.add(pep)
            if 'Weak Binders (WB)' in binding_types and wb_count > 0: wb_peps.add(pep)
            if 'Non-Binders (NB)' in binding_types and nb_count > 0: nb_peps.add(pep)

    if not (sb_peps or wb_peps or nb_peps):
        st.warning("No peptides matched the selected criteria.")
        return False

    # 3. Get original headers -- and the protein each peptide came from
    pep_index = build_peptide_protein_index(wanted=set(peptide_data))
    peptide_to_header = {pep: rec["headers"][0]
                         for pep, rec in pep_index.items() if rec["headers"]}

    def write_pep_fasta(pep_set, filename):
        if not pep_set: return 0
        path = INTERMEDIATE_DIR / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'w') as f:
            for pep in sorted(list(pep_set)):
                header = peptide_to_header.get(pep, pep)
                f.write(f">{header}\n{pep}\n")
        return len(pep_set)
        
    c_sb = write_pep_fasta(sb_peps, "inputs/SB_peptides.fasta")
    c_wb = write_pep_fasta(wb_peps, "inputs/WB_peptides.fasta")
    c_nb = write_pep_fasta(nb_peps, "inputs/NB_peptides.fasta")
    
    master_fasta = INTERMEDIATE_DIR / "master_proteins.fasta"
    pc_sb, pc_wb, pc_nb = 0, 0, 0
    
    if master_fasta.exists() and (sb_peps or wb_peps or nb_peps):
        f_sb = open(INTERMEDIATE_DIR / "inputs" / "SB_proteins.fasta", 'w') if sb_peps else None
        f_wb = open(INTERMEDIATE_DIR / "inputs" / "WB_proteins.fasta", 'w') if wb_peps else None
        f_nb = open(INTERMEDIATE_DIR / "inputs" / "NB_proteins.fasta", 'w') if nb_peps else None
        
        seen_sb, seen_wb, seen_nb = set(), set(), set()
        
        with open(master_fasta, 'r') as f_in:
            pid, seq_lines = None, []
            def process_protein(p_id, p_seq_lines):
                nonlocal pc_sb, pc_wb, pc_nb
                full_seq = "".join(p_seq_lines)
                
                if f_sb and p_id not in seen_sb:
                    if any(pep in full_seq for pep in sb_peps):
                        f_sb.write(f">{p_id}\n{full_seq}\n")
                        seen_sb.add(p_id); pc_sb += 1
                
                if f_wb and p_id not in seen_wb:
                    if any(pep in full_seq for pep in wb_peps):
                        f_wb.write(f">{p_id}\n{full_seq}\n")
                        seen_wb.add(p_id); pc_wb += 1
                        
                if f_nb and p_id not in seen_nb:
                    if any(pep in full_seq for pep in nb_peps):
                        f_nb.write(f">{p_id}\n{full_seq}\n")
                        seen_nb.add(p_id); pc_nb += 1

            for line in f_in:
                line = line.strip()
                if line.startswith(">"):
                    if pid: process_protein(pid, seq_lines)
                    pid, seq_lines = line[1:].split()[0], []
                else: seq_lines.append(line)
            if pid: process_protein(pid, seq_lines)
            
        if f_sb: f_sb.close()
        if f_wb: f_wb.close()
        if f_nb: f_nb.close()

    # --- Generate Promiscuity / Binding Summary ---
    summary_rows = []
    for pep in (sb_peps | wb_peps | nb_peps):
        data = peptide_data[pep]
        
        levels = [lvl for lvl, p_set in [("SB", sb_peps), ("WB", wb_peps), ("NB", nb_peps)] if pep in p_set]
        
        # Carry the source protein across. Without these columns the summary
        # names a peptide and nothing else, so there was no way to get from a
        # strong binder back to the protein it came out of without re-deriving
        # the mapping by hand from peptide.fasta.
        ann = pep_index.get(pep, {})
        # UniProt_ID is the accession the rest of the pipeline is keyed on, so
        # this CSV joins straight onto the DeepLoc, DeepTMHMM and Vaxign-ML
        # results. Header_Accession is what NetMHC itself saw, and differs
        # wherever FragPipe's "Mapped Proteins" overrode the protein column.
        uniprot = ann.get("uniprot_ids", [])
        header_acc = ann.get("accessions", [])
        summary_rows.append({
            "Peptide": pep,
            "UniProt_ID": "; ".join(uniprot),
            "Header_Accession": "; ".join(header_acc) if header_acc != uniprot else "",
            "Entry_Name": "; ".join(ann.get("entries", [])),
            "Gene": "; ".join(ann.get("genes", [])),
            "Protein_Description": "; ".join(ann.get("descriptions", [])),
            "FASTA_Header": "; ".join(ann.get("headers", [])),
            "N_Source_Proteins": len(ann.get("proteins", [])),
            "Binding_Levels": ", ".join(levels),
            "SB_Allele_Count": len(data['SB_alleles']),
            "SB_Allele_List": ", ".join(sorted(data['SB_alleles'])),
            "WB_Allele_Count": len(data['WB_alleles']),
            "WB_Allele_List": ", ".join(sorted(data['WB_alleles'])),
            "NB_Allele_Count": len(data['NB_alleles']),
            "NB_Allele_List": ", ".join(sorted(data['NB_alleles'])),
        })
    if summary_rows:
        summary_path = INTERMEDIATE_DIR / "inputs" / "mhc_filtered_summary.csv"
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        # Sort by the sum of allele counts to bring most promiscuous to top in raw file
        df_summary = pd.DataFrame(summary_rows)
        df_summary['Total_Events'] = df_summary['SB_Allele_Count'] + df_summary['WB_Allele_Count']
        df_summary = df_summary.sort_values(by="Total_Events", ascending=False).drop(columns=['Total_Events'])
        df_summary.insert(0, 'S.No.', range(1, 1 + len(df_summary)))
        df_summary.to_csv(summary_path, index=False)

    if c_sb > 0: st.success(f"Generated `inputs/SB_peptides.fasta` ({c_sb}) and `inputs/SB_proteins.fasta` ({pc_sb})")
    if c_wb > 0: st.success(f"Generated `inputs/WB_peptides.fasta` ({c_wb}) and `inputs/WB_proteins.fasta` ({pc_wb})")
    if c_nb > 0: st.success(f"Generated `inputs/NB_peptides.fasta` ({c_nb}) and `inputs/NB_proteins.fasta` ({pc_nb})")

    # Save filter choices to metadata
    config.update_project_metadata(PROJECT_PATH, "mhc_filtering",
        inputs={"mhc_tools": mhc_tools},
        outputs={
            "summary_csv": str(summary_path),
            "SB_peptides": str(INTERMEDIATE_DIR / "inputs" / "SB_peptides.fasta"),
            "WB_peptides": str(INTERMEDIATE_DIR / "inputs" / "WB_peptides.fasta"),
            "NB_peptides": str(INTERMEDIATE_DIR / "inputs" / "NB_peptides.fasta"),
            "SB_proteins": str(INTERMEDIATE_DIR / "inputs" / "SB_proteins.fasta"),
            "WB_proteins": str(INTERMEDIATE_DIR / "inputs" / "WB_proteins.fasta"),
            "NB_proteins": str(INTERMEDIATE_DIR / "inputs" / "NB_proteins.fasta"),
        },
        parameters={
            "binding_types": list(binding_types),
            "mhc_sources": list(mhc_tools),
            "use_promiscuity": use_promiscuity,
            "promiscuity_threshold": promiscuity_threshold,
            "counts": {"SB_peptides": c_sb, "WB_peptides": c_wb, "NB_peptides": c_nb}
        }
    )

    return True

# Sidebar Navigation
with st.sidebar:
    st.markdown(ui.sidebar_brand(), unsafe_allow_html=True)

    if st.button("Home", key="veda_go_home", use_container_width=True,
                 icon=":material/home:",
                 help="Back to the project chooser"):
        projects_mod.go_home()
        safe_rerun()

    if ACTIVE is not None:
        st.markdown('<div class="veda-eyebrow">Open project</div>',
                    unsafe_allow_html=True)
        _warn = projects_mod.space_warning(PROJECT_PATH)
        st.markdown(ui.project_card(ACTIVE, warning=_warn),
                    unsafe_allow_html=True)
        if LOCK_CLASH:
            st.warning(
                f"Also open in another window since "
                f"{LOCK_CLASH.get('since', 'recently')}"
                + (f" on {LOCK_CLASH.get('host')}"
                   if LOCK_CLASH.get("host") != socket.gethostname() else "")
                + ". Running a step from both will interleave writes into the "
                  "same folder.",
                icon="\u26a0\ufe0f")

    if VIEW == "pipeline":
        st.markdown('<div class="veda-eyebrow">Pipeline</div>',
                    unsafe_allow_html=True)
        # Per-step icons and status, baked into CSS because st.radio option
        # labels are plain text. ui.step_styles explains the nth-child rules.
        st.markdown(ui.step_styles(ui.statuses_for(PROJECT_PATH)),
                    unsafe_allow_html=True)
        step = st.radio(
            "Pipeline Steps",
            projects_mod.STEP_LABELS,
            key="pipeline_step_radio",
            label_visibility="collapsed",
            # Streamlit renders option labels as Markdown, and "1. " at the
            # start of a line is an ordered-list marker -- so every step
            # number was being parsed away and the sidebar showed bare names.
            # Escaping the dot restores the number without touching the option
            # values, which the `step == "..."` branches below compare against.
            format_func=lambda s: s.replace(". ", r"\. ", 1),
        )

        if ACTIVE.get("status") != "finished":
            if st.button("Mark project finished", key="veda_mark_done",
                         use_container_width=True,
                         help="A project that deliberately skips tools is "
                              "finished before 12 of 12"):
                projects_mod.mark_finished(projects_mod.app_state(),
                                           ACTIVE["id"])
                safe_rerun()
        else:
            st.caption("\u2713 Marked finished")
            if st.button("Reopen project", key="veda_unmark_done",
                         use_container_width=True):
                projects_mod.mark_finished(projects_mod.app_state(),
                                           ACTIVE["id"], finished=False)
                safe_rerun()
    else:
        # On the home page there is no step to be on. The chain of
        # `step == "..."` branches below matches nothing, and the home block
        # stops the script before reaching them anyway.
        step = None

    # The activity log is write-only unless it can be read without leaving the
    # app, which is the state every per-tool log file was already in.
    st.divider()
    with st.expander("Activity log", icon=":material/receipt_long:"):
        _logs = veda_log.current_log_files()
        _runs = veda_log.summarise_runs()
        _errs = veda_log.read_events(limit=10, level="error",
                                     session_only=False)
        _inst = veda_log.install_history()
        _last_i = _last_d = None
        if _inst:
            _last_i = next((i["when"] for i in reversed(_inst)
                            if i["kind"] == "install"), None)
            _last_d = next((i["when"] for i in reversed(_inst)
                            if i["kind"] == "doctor"), None)

        def _when(value, never="never"):
            """A timestamp, trimmed to the minute and without the T."""
            if not value:
                return f'<span class="veda-log-v quiet">{never}</span>'
            return ui._esc(str(value).replace("T", " ")[:16])

        # One grid, so every label shares a left edge and every value shares
        # its own -- the five separate captions this replaced each wrapped on
        # their own and lined up with nothing.
        _rows = [
            ("Session", f'<span class="veda-log-v mono">'
                        f'{ui._esc(veda_log.session_id() or "—")}</span>', "mono"),
            ("Runs", ui.log_badge(f"{len(_runs)} recorded",
                                  "" if _runs else "zero"), ""),
            ("Errors", ui.log_badge(f"{len(_errs)} recent", "bad")
                       if _errs else ui.log_badge("none", "zero"), ""),
            ("Installed", _when(_last_i, "unknown"), ""),
            ("Doctor", _when(_last_d, "never run"), ""),
            ("Folder", f'<span class="veda-log-v mono">'
                       f'{ui._esc(str(_logs["dir"]))}</span>', "mono"),
        ]
        st.markdown(ui.log_panel(_rows), unsafe_allow_html=True)

        if _runs:
            _df = pd.DataFrame(_runs)
            st.dataframe(
                _df[[c for c in ("step", "status", "elapsed_s", "started",
                                 "error") if c in _df.columns]].tail(15),
                use_container_width=True, hide_index=True,
            )
        else:
            st.caption("No step has been run on this machine yet.")

        if _errs:
            st.markdown(f"**Last {len(_errs)} error(s)**")
            for _e in reversed(_errs):
                st.markdown(
                    f"- `{_e.get('ts','')}` **{_e.get('step') or _e.get('category')}** — "
                    f"{_e.get('error') or _e.get('reason') or _e.get('action')}"
                )

        if _logs["activity"] and Path(_logs["activity"]).exists():
            try:
                st.download_button(
                    "Download log",
                    data=Path(_logs["activity"]).read_bytes(),
                    file_name="veda-activity.log", mime="text/plain",
                    icon=":material/download:", use_container_width=True,
                )
            except Exception:
                pass

# ---------------------------------------------------------
# HOME: choose a project, or make one
# ---------------------------------------------------------
# Reached whenever no project is open. st.stop() at the end ends the script
# run, so the fourteen step blocks below are never evaluated here -- they all
# assume a project directory to read.
if VIEW == "home":
    # Re-read the registry from disk and bring every cached stage back in line
    # with what is actually in each folder. Done on every draw of this page,
    # as asked: a progress bar that disagrees with the directory is worse than
    # no progress bar.
    REGISTRY = projects_mod.reload_app_state()
    projects_mod.refresh(REGISTRY)

    _all = list(REGISTRY.get("projects", []))
    _archived = [r for r in _all if r.get("status") == "archived"]
    _visible = [r for r in _all if r.get("status") != "archived"]
    _missing = [r for r in _visible if projects_mod.moved_away(r)]
    _ongoing = [r for r in _visible
                if r.get("status") != "finished" and r not in _missing]
    _with_output = [r for r in _visible
                    if (r.get("stage") or {}).get("has_results")
                    and r not in _missing]

    _panel = st.session_state.get("veda_home_panel")
    if not _all:
        # First run: there is nothing to open, so go straight to the one
        # thing that can be done rather than showing two dead buttons.
        _panel = "new"

    st.markdown(ui.home_lead(), unsafe_allow_html=True)
    st.markdown(ui.counters_line(REGISTRY), unsafe_allow_html=True)

    # --- projects whose data is no longer where they say -------------------
    # Shown before anything else: it is the only state the user must act on.
    for _m in _missing:
        with st.container(border=True):
            st.warning(
                f"**{_m.get('name')}** had results, but nothing is at "
                f"`{_m.get('directory')}` any more. If you moved the folder, "
                f"point it at the new place.", icon=":material/folder_off:")
            _newdir = widgets.directory_picker(
                f"veda_reloc_{_m['id']}", mode="existing",
                start=Path(_m.get("directory", "")).parent
                if Path(_m.get("directory", "")).parent.is_dir() else None,
                prompt="Find the folder its data is in now",
                manual_label="or type the new path")
            _r1, _r2 = st.columns([1.2, 3])
            with _r1:
                if st.button("Use this folder", key=f"veda_relocbtn_{_m['id']}",
                             type="primary", use_container_width=True):
                    try:
                        _rec, _info = projects_mod.relocate(
                            REGISTRY, _m["id"], _newdir)
                        st.success(
                            f"Found {_info['done']} of {_info['total']} steps "
                            f"at {_rec['directory']}.")
                        safe_rerun()
                    except projects_mod.ProjectError as _e:
                        st.error(str(_e))
            with _r2:
                if st.button("Remove it from the list instead",
                             key=f"veda_relocdrop_{_m['id']}"):
                    projects_mod.remove(REGISTRY, _m["id"])
                    safe_rerun()

    # --- the three ways in -------------------------------------------------
    # Order and wording come from ui.HOME_CARDS: New Run first, because that
    # is the one action that works on a fresh install.
    _counts = {
        "open": (f"{len(_ongoing)} unfinished" if _ongoing else "none yet",
                 not _ongoing),
        "new": ("", False),
        "results": (f"{len(_with_output)} with output" if _with_output
                    else "none yet", not _with_output),
    }
    _cols = st.columns(3, gap="medium")
    for _col, (_key, _icon, _title, _body) in zip(_cols, ui.HOME_CARDS):
        with _col:
            with st.container(border=True):
                _ctext, _cempty = _counts[_key]
                st.markdown(ui.home_card(_icon, _title, _body, _ctext, _cempty),
                            unsafe_allow_html=True)
                _blocked = ((_key == "open" and not _ongoing)
                            or (_key == "results" and not _with_output))
                if st.button(_title, key=f"veda_home_{_key}",
                             use_container_width=True,
                             type="primary" if _key == "new" else "secondary",
                             disabled=_blocked):
                    st.session_state["veda_home_panel"] = _key
                    safe_rerun()

    st.markdown("")

    # --- recent runs -------------------------------------------------------
    # With no panel open, this page was three cards and then half a screen of
    # white. The list behind "Open a Run" is what the next click almost always
    # is, so the most recent few are shown here rather than kept behind a
    # button. Projects whose folder has gone are left out: they already have
    # their own block at the top of the page, and it asks for an answer.
    if _panel is None:
        _recent = sorted(
            [r for r in _visible if r not in _missing],
            key=lambda r: str(r.get("last_opened") or r.get("created") or ""),
            reverse=True)[:5]
        if _recent:
            st.markdown("#### Recent runs")
            for _r in _recent:
                with st.container(border=True):
                    _rc1, _rc2 = st.columns([6, 1.1])
                    with _rc1:
                        st.markdown(ui.project_row(_r), unsafe_allow_html=True)
                    with _rc2:
                        if st.button("Open", key=f"veda_recent_{_r['id']}",
                                     type="primary",
                                     use_container_width=True):
                            projects_mod.open_project(_r, None)
                            st.session_state["veda_home_panel"] = None
                            safe_rerun()
            if len(_visible) > len(_recent):
                st.caption(f"{len(_visible) - len(_recent)} more under "
                           "**Open a Run**.")

    def _export_panel(rec, prefix):
        """Write the project out as a zip, to hand to someone else."""
        st.caption(
            "**Results & figures** is what a collaborator or a reviewer "
            "wants: the collected tables, the publication figures and the "
            "settings, without the raw tool output a finished run buries "
            "them in. **Everything** is the whole folder, byte for byte.")
        _e1, _e2 = st.columns([1.1, 2])
        with _e1:
            _scope = st.radio(
                "What to include", ["Results & figures", "Everything"],
                key=f"{prefix}_zipscope_{rec['id']}", label_visibility="collapsed")
        with _e2:
            _dest = st.text_input(
                "Where to write the .zip",
                value=str(Path(rec.get("directory", ".")).parent),
                key=f"{prefix}_zipdest_{rec['id']}")
        _z1, _z2 = st.columns([1.1, 2])
        with _z2:
            # Walking the tree is the expensive half of an export, so the
            # size is offered rather than computed on every draw: a finished
            # project is tens of thousands of files.
            if st.button("How big would it be?", type="tertiary",
                         key=f"{prefix}_zipsize_{rec['id']}"):
                try:
                    _items, _bytes = projects_mod.export_contents(
                        rec.get("directory", ""),
                        "all" if _scope == "Everything" else "results")
                    st.caption(
                        f"{len(_items)} files, "
                        f"{projects_mod.human_bytes(_bytes)} before compression.")
                except projects_mod.ProjectError as _e:
                    st.caption(str(_e))
        if _z1.button("Create the zip", key=f"{prefix}_zip_{rec['id']}",
                      icon=":material/folder_zip:"):
            _mode = "all" if _scope == "Everything" else "results"
            try:
                with st.spinner("Collecting files and compressing…"):
                    _out, _n, _bytes = projects_mod.export_zip(
                        REGISTRY, rec["id"], _dest, mode=_mode)
                veda_log.event("project", "exported", project=rec["id"],
                               mode=_mode, files=_n, path=str(_out))
                st.success(
                    f"{_n} files ({projects_mod.human_bytes(_bytes)} before "
                    f"compression) written to `{_out}`.")
            except projects_mod.ProjectError as _e:
                st.error(str(_e))
            except Exception as _e:               # noqa: BLE001 - shown, not raised
                st.error(f"Export failed: {_e}")

    def _project_actions(rec, prefix):
        """Rename, note, export, duplicate, archive and delete, for one project."""
        with st.expander("Manage", icon=":material/tune:", expanded=False):
            _n1, _n2 = st.columns([4, 1.2])
            with _n1:
                _newname = st.text_input("Name", value=rec.get("name", ""),
                                         key=f"{prefix}_name_{rec['id']}")
            with _n2:
                st.markdown("<div style='height:1.72rem'></div>",
                            unsafe_allow_html=True)
                if st.button("Rename", key=f"{prefix}_ren_{rec['id']}",
                             use_container_width=True):
                    try:
                        projects_mod.rename(REGISTRY, rec["id"], _newname)
                        safe_rerun()
                    except projects_mod.ProjectError as _e:
                        st.error(str(_e))

            # A name is not enough six months later. This is the place to
            # write down which antigen, which hypothesis, which parameters.
            _note = st.text_area(
                "Notes", value=rec.get("note", ""), height=80,
                key=f"{prefix}_note_{rec['id']}",
                placeholder="What this run is: the organism, the antigen, "
                            "the question it was meant to answer.")
            if st.button("Save notes", key=f"{prefix}_notebtn_{rec['id']}"):
                projects_mod.set_note(REGISTRY, rec["id"], _note)
                safe_rerun()

            st.divider()
            _export_panel(rec, prefix)

            st.divider()
            st.caption(
                "**Duplicate** copies the project's settings into a new folder "
                "so the same input can be re-run with different parameters. "
                "Tool output is left behind unless you ask for it — a "
                "finished project's folder can be tens of gigabytes, and "
                "copied output would read as progress already made.")
            _d1, _d2 = st.columns([2, 2])
            with _d1:
                _dupname = st.text_input(
                    "New name", value=f"{rec.get('name','')} (copy)",
                    key=f"{prefix}_dupname_{rec['id']}")
            with _d2:
                _dupdir = st.text_input(
                    "New folder", placeholder="/path/to/new/folder",
                    key=f"{prefix}_dupdir_{rec['id']}")
            _copy = st.checkbox("Copy the tool output too",
                                key=f"{prefix}_dupdata_{rec['id']}")
            if st.button("Duplicate", key=f"{prefix}_dup_{rec['id']}",
                         icon=":material/content_copy:"):
                try:
                    _new = projects_mod.duplicate(
                        REGISTRY, rec["id"], _dupname, _dupdir,
                        copy_data=_copy)
                    st.success(f"Created “{_new['name']}”.")
                    safe_rerun()
                except projects_mod.ProjectError as _e:
                    st.error(str(_e))

            st.divider()
            _a1, _a2 = st.columns(2)
            with _a1:
                if st.button("Archive", key=f"{prefix}_arch_{rec['id']}",
                             use_container_width=True,
                             icon=":material/inventory_2:",
                             help="Hide it from these lists. Nothing is deleted."):
                    projects_mod.archive(REGISTRY, rec["id"])
                    safe_rerun()
            with _a2:
                if rec.get("status") == "finished":
                    if st.button("Reopen", key=f"{prefix}_reopen_{rec['id']}",
                                 use_container_width=True,
                                 icon=":material/lock_open:"):
                        projects_mod.mark_finished(REGISTRY, rec["id"],
                                                   finished=False)
                        safe_rerun()
                elif st.button("Mark finished", key=f"{prefix}_fin_{rec['id']}",
                               use_container_width=True,
                               icon=":material/task_alt:"):
                    projects_mod.mark_finished(REGISTRY, rec["id"])
                    safe_rerun()

            st.divider()
            _wipe = st.checkbox(
                f"Also delete the folder `{rec.get('directory','')}` and "
                "everything in it",
                key=f"{prefix}_wipe_{rec['id']}")
            _typed = st.text_input(
                f"Type the project name to confirm removal",
                key=f"{prefix}_confirm_{rec['id']}",
                placeholder=rec.get("name", ""))
            _danger = st.container(key=f"vedadanger_{prefix}_{rec['id']}")
            if _danger.button("Remove project", key=f"{prefix}_del_{rec['id']}",
                              icon=":material/delete:"):
                if _typed.strip() != rec.get("name", "").strip():
                    st.error("The name typed does not match. Nothing removed.")
                else:
                    try:
                        _gone = projects_mod.remove(
                            REGISTRY, rec["id"], delete_files=_wipe)
                        veda_log.event("project", "removed", project=rec["id"],
                                       deleted_files=_gone)
                        safe_rerun()
                    except projects_mod.ProjectError as _e:
                        st.error(str(_e))

    #: Above this many, a list stops being something you read and starts
    #: being something you search.
    SEARCH_THRESHOLD = 6

    def _project_list(records, action_label, step, prefix):
        shown = records
        if len(records) > SEARCH_THRESHOLD:
            _q = st.text_input(
                "Search", key=f"{prefix}_search",
                placeholder="Search by name, folder or note",
                label_visibility="collapsed")
            shown = projects_mod.search(records, _q)
            if not shown:
                st.caption(f"Nothing matches “{_q}”.")
            elif _q:
                st.caption(f"{len(shown)} of {len(records)} projects.")
        for _r in shown:
            with st.container(border=True):
                _c1, _c2 = st.columns([5, 1.2])
                with _c1:
                    st.markdown(ui.project_row(_r), unsafe_allow_html=True)
                with _c2:
                    if st.button(action_label, key=f"{prefix}_go_{_r['id']}",
                                 type="primary", use_container_width=True):
                        projects_mod.open_project(_r, step)
                        st.session_state["veda_home_panel"] = None
                        safe_rerun()
                _project_actions(_r, prefix)

    # --- panels ------------------------------------------------------------
    if _panel == "open" and _ongoing:
        st.markdown("#### Unfinished projects")
        _project_list(_ongoing, "Resume", None, "veda_open")

    elif _panel == "new":
        st.markdown("#### New run")
        with st.container(border=True):
            if not _all:
                st.info(
                    "Nothing is set up yet. Give this analysis a name and "
                    "choose where its data should live — everything the "
                    "pipeline writes goes into that folder.",
                    icon=":material/rocket_launch:")
            _name = st.text_input("Project name", placeholder="e.g. Tau screen",
                                  key="veda_new_name")
            # Browsing is the main route: the external disk is mounted
            # somewhere nobody types from memory, and a mistyped path makes a
            # project in a folder no one looks in again.
            _dir = widgets.directory_picker(
                "veda_new", mode="new", suggest_name=_name,
                start=Path.home(),
                prompt="Where should its data live?",
                manual_label="or add the path manually")

            if st.button("Create & start", type="primary", key="veda_create",
                         icon=":material/play_arrow:"):
                try:
                    _rec, _adopted = projects_mod.create(
                        REGISTRY, _name, _dir)
                    veda_log.event("project", "created",
                                   project=_rec["id"],
                                   directory=_rec["directory"])
                    if _adopted:
                        st.success(
                            f"That folder already holds output from "
                            f"{_rec['stage']['done']} steps — adopted "
                            f"as “{_rec['name']}”.")
                    projects_mod.open_project(
                        _rec, None if _adopted else "1. Upload & Filter")
                    st.session_state["veda_home_panel"] = None
                    safe_rerun()
                except projects_mod.ProjectError as _e:
                    st.error(str(_e))

    elif _panel == "results" and _with_output:
        st.markdown("#### Projects with output")
        _project_list(_with_output, "Open", "13. Results", "veda_res")

    # --- archived ----------------------------------------------------------
    if _archived:
        with st.expander(f"Archived ({len(_archived)})",
                         icon=":material/inventory_2:", expanded=False):
            for _r in _archived:
                _c1, _c2 = st.columns([5, 1.2])
                with _c1:
                    st.markdown(ui.project_row(_r), unsafe_allow_html=True)
                with _c2:
                    if st.button("Unarchive", key=f"veda_unarch_{_r['id']}",
                                 use_container_width=True):
                        projects_mod.archive(REGISTRY, _r["id"], archived=False)
                        safe_rerun()

    _sync_url()
    st.stop()


# ---------------------------------------------------------
# STEP 1: Upload & Filter
# ---------------------------------------------------------
if step == "1. Upload & Filter":
    st.markdown(ui.step_header("1. Upload & Filter", "Load a FragPipe table or a protein FASTA, filter it, and build the peptide set."),
                unsafe_allow_html=True)

    auto_load_errs = []
    # 1. Load previous state from file if session is empty
    if st.session_state['protein_df'] is None and st.session_state['filtered_df'] is None and PROJECT_CONFIG.exists():
        try:
            with open(PROJECT_CONFIG, 'r') as f:
                data = json.load(f)
            
            # Check if we have an uploaded file recorded
            if "uploaded_filename" in data:
                # Same reduction as on the way in: a project_config.json written
                # before safe_upload_path existed can still hold a path-ish name.
                original_file = safe_upload_path(UPLOAD_DIR, data["uploaded_filename"])
                if original_file and original_file.exists():
                    input_type = data.get("input_type", "fragpipe")
                    
                    if input_type == "fasta":
                        # FASTA Load
                        with open(original_file, "rb") as f:
                            df = parse_fasta_content(f.read())
                        st.session_state['filtered_df'] = df
                        st.session_state['protein_df'] = df
                        st.session_state['peptide_count'] = len(df)
                        st.session_state['selected_species_list'] = data.get("selected_organisms_keywords", [])
                        safe_rerun()
                    else:
                        # FragPipe Load
                        base_df, logs, stats = proteins.load_and_filter_fragpipe(
                            original_file, data.get("selected_organisms_keywords", [])
                        )
                        
                        if base_df is not None:
                            st.session_state['filtered_df'] = base_df.copy()
                            st.session_state['peptide_count'] = stats.get('n_peptides', 0)
                            st.session_state['selected_species_list'] = data.get("selected_organisms_keywords", [])
                            
                            # If we ALSO have fetched sequences, restore the full protein_df
                            if "fetched_sequences" in data:
                                base_df['Sequence'] = base_df['UniProtID'].map(data["fetched_sequences"])
                                st.session_state['protein_df'] = base_df.dropna(subset=['Sequence'])
                            
                            safe_rerun()
                        else:
                            for msg in logs:
                                if "❌" in msg: auto_load_errs.append(plain_message(msg))
        except Exception as e:
            st.warning(f"Could not auto-load project state: {e}")

    # Display Project Metadata (File Name, Size, Species)
    if PROJECT_CONFIG.exists():
        try:
            with open(PROJECT_CONFIG, 'r') as f:
                meta = json.load(f)
            
            if "uploaded_filename" in meta:
                f_name = meta["uploaded_filename"]
                f_path = UPLOAD_DIR / f_name
                f_size_str = "Unknown"
                if f_path.exists():
                    sz = f_path.stat().st_size
                    f_size_str = f"{sz/1024:.2f} KB" if sz < 1024*1024 else f"{sz/(1024*1024):.2f} MB"
                
                species_list = meta.get("selected_organisms_keywords", [])
                species_disp = ", ".join(species_list) if species_list else "None"
                st.info(f"**Active file:** `{f_name}`  ·  **Size:** `{f_size_str}`  ·  **Species:** `{species_disp}`", icon=":material/description:")
        except Exception:
            pass

    # 2. File Upload UI
    st.subheader("Input Data")
    input_source = st.radio("Source Type:", ["FragPipe Output", "Protein FASTA"], horizontal=True)

    if input_source == "Protein FASTA":
        uploaded_file = st.file_uploader("Upload Protein FASTA", type=["fasta", "fa"], key="fasta_uploader")
        if uploaded_file:
            if st.button("Process FASTA", use_container_width=True):
                with st.spinner("Processing FASTA..."):
                    # Save File
                    save_path = safe_upload_path(UPLOAD_DIR, uploaded_file.name)
                    if save_path is None:
                        st.error("Rejected upload: the file name is not a plain file name.")
                        veda_log.warn("data", "upload_rejected", reason="unsafe filename",
                                      name=uploaded_file.name)
                        st.stop()
                    veda_log.data_event("upload", dest=str(save_path),
                                        original_name=uploaded_file.name,
                                        bytes=getattr(uploaded_file, "size", None))
                    with open(save_path, "wb") as f: f.write(uploaded_file.getbuffer())
                    
                    # Parse
                    df = parse_fasta_content(uploaded_file.getvalue())
                    timestamp = datetime.datetime.now().isoformat()
                    
                    # Update Config
                    cfg = {
                        "uploaded_filename": uploaded_file.name, 
                        "input_type": "fasta", 
                        "upload_timestamp": timestamp,
                        "selected_organisms_keywords": [],
                        "found_species_in_input": ["FASTA (Unknown)"],
                        "validation_status": "success",
                        "validation_timestamp": timestamp,
                        "validation_logs": ["FASTA processed successfully."]
                    }
                    with open(PROJECT_CONFIG, 'w') as f: json.dump(cfg, f, indent=4)
                    
                    # Update State
                    st.session_state['filtered_df'] = df
                    st.session_state['protein_df'] = df
                    st.session_state['peptide_count'] = len(df)
                    
                    # Generate peptide.fasta (copy of input for FASTA mode)
                    pep_fasta = PROJECT_PATH / "peptide.fasta"
                    with open(pep_fasta, "wb") as f: f.write(uploaded_file.getvalue())
                    
                    config.update_project_metadata(PROJECT_PATH, "upload_and_filter",
                        inputs={"filename": uploaded_file.name},
                        outputs={"n_sequences": len(df)},
                        parameters={"type": "fasta"}
                    )

                    st.success(f"Loaded {len(df)} sequences.")
                    time.sleep(1)
                    safe_rerun()
        
        # Set validation status for downstream logic
        is_validated = st.session_state.get('protein_df') is not None

    else:
        # FragPipe Logic
        uploaded_file = st.file_uploader("Upload FragPipe Output (TSV/Excel)", type=["tsv", "xlsx", "csv"], key="fragpipe_uploader")
        
        # Species Selector
        species_labels = list(config.PipelineSettings.SPECIES_MAP.keys())
        
        if 'selected_species_list' not in st.session_state:
            st.session_state.selected_species_list = []

        def add_species():
            val = st.session_state.get("species_adder")
            if val and val != "Select species..." and val not in st.session_state.selected_species_list:
                st.session_state.selected_species_list.append(val)
            # Reset to placeholder
            st.session_state.species_adder = "Select species..."

        available_species = ["Select species..."] + [s for s in species_labels if s not in st.session_state.selected_species_list]
        st.selectbox("Filter Target Species:", available_species, key="species_adder", on_change=add_species)

        # Custom Species Input
        c_cust1, c_cust2 = st.columns([3, 1])
        with c_cust1:
            st.text_input("Or add custom species keyword (e.g., PIG):", key="custom_species_input")
        with c_cust2:
            st.markdown("<div style='margin-top: 28px;'></div>", unsafe_allow_html=True)
            if st.button("Add Custom"):
                val = st.session_state.get("custom_species_input", "").strip().upper()
                if val and val not in st.session_state.selected_species_list:
                    st.session_state.selected_species_list.append(val)
                    safe_rerun()

        if st.session_state.selected_species_list:
            st.markdown(f"**Selected Species:** {', '.join(st.session_state.selected_species_list)}")
            if st.button("Clear Selection", key="clear_species"):
                st.session_state.selected_species_list = []
                safe_rerun()

        selected_labels = st.session_state.selected_species_list
        selected_keywords = [config.PipelineSettings.SPECIES_MAP.get(k, k) for k in selected_labels]

        # Determine validation status
        is_validated = st.session_state.get('filtered_df') is not None

        # Action Buttons
        if uploaded_file:
            col_val, col_gen = st.columns([1, 1])
            
            with col_val:
                if st.button("Validate & Filter", use_container_width=True):
                    if not selected_labels:
                        st.error("Please select a species.")
                    else:
                        with st.spinner("Processing..."):
                            # Save File
                            save_path = safe_upload_path(UPLOAD_DIR, uploaded_file.name)
                            if save_path is None:
                                st.error("Rejected upload: the file name is not a plain file name.")
                                veda_log.warn("data", "upload_rejected", reason="unsafe filename",
                                              name=uploaded_file.name)
                                st.stop()
                            veda_log.data_event("upload", dest=str(save_path),
                                                original_name=uploaded_file.name,
                                                bytes=getattr(uploaded_file, "size", None))
                            with open(save_path, "wb") as f:
                                f.write(uploaded_file.getbuffer())
                            
                            # Update Config
                            try:
                                with open(PROJECT_CONFIG, 'r') as f: cfg = json.load(f)
                            except (FileNotFoundError, json.JSONDecodeError): 
                                cfg = {}
                            cfg["uploaded_filename"] = uploaded_file.name
                            cfg["input_type"] = "fragpipe"
                            cfg["selected_organisms_keywords"] = selected_keywords
                            with open(PROJECT_CONFIG, 'w') as f: json.dump(cfg, f, indent=4)

                            # Run Logic
                            df, logs, stats = proteins.load_and_filter_fragpipe(save_path, selected_keywords)
                            for msg in logs:
                                if "❌" in msg: st.error(plain_message(msg))
                                else: st.success(plain_message(msg))
                            
                            st.session_state['filtered_df'] = df
                            st.session_state['peptide_count'] = stats.get('n_peptides', 0)
                            
                            config.update_project_metadata(PROJECT_PATH, "upload_and_filter", 
                                inputs={"filename": uploaded_file.name}, 
                                outputs={"n_peptides": stats.get('n_peptides'), "n_proteins": stats.get('n_proteins')},
                                parameters={"species_keywords": selected_keywords}
                            )
                            safe_rerun()

            with col_gen:
                if st.button("Generate peptide.fasta", use_container_width=True, disabled=not is_validated, icon=":material/description:"):
                    with st.spinner("Generating peptide.fasta..."):
                        # Save File (ensure it exists)
                        save_path = safe_upload_path(UPLOAD_DIR, uploaded_file.name)
                        if save_path is None:
                            st.error("Rejected upload: the file name is not a plain file name.")
                            veda_log.warn("data", "upload_rejected", reason="unsafe filename",
                                          name=uploaded_file.name)
                            st.stop()
                        veda_log.data_event("upload", dest=str(save_path),
                                            original_name=uploaded_file.name,
                                            bytes=getattr(uploaded_file, "size", None))
                        with open(save_path, "wb") as f:
                            f.write(uploaded_file.getbuffer())
                        
                        output_fasta = PROJECT_PATH / "peptide.fasta"
                        # Use selected_keywords for filtering to match the pipeline context
                        success, msg = proteins.generate_peptide_fasta(save_path, output_fasta, selected_keywords)
                        
                        if success:
                            st.success(msg)
                        else:
                            st.error(msg)
            
            if is_validated:
                st.success("File has been validated and filtered.")
                
                df_val = st.session_state.get('filtered_df')
                if df_val is not None:
                    n_prots = len(df_val)
                    n_total_peps = 0
                    n_unique_peps = 0
                    
                    if 'Initial_Peptides' in df_val.columns:
                        all_peps = []
                        for peps in df_val['Initial_Peptides'].dropna():
                            if isinstance(peps, list):
                                all_peps.extend(peps)
                        
                        valid_peps = [str(p).strip() for p in all_peps if p is not None and str(p).strip() and str(p).lower() != 'nan']
                        n_total_peps = len(valid_peps)
                        n_unique_peps = len(set(valid_peps))
                    else:
                        n_total_peps = n_prots
                        n_unique_peps = n_prots

                    st.markdown(ui.section_header("Target Species Statistics", "ui:chart"), unsafe_allow_html=True)
                    c1, c2, c3 = st.columns(3)
                    c1.metric("Total Peptides", n_total_peps, help="Total peptides matched in target species")
                    c2.metric("Unique Peptides", n_unique_peps, help="Unique peptide sequences")
                    c3.metric("Proteins to Fetch", n_prots, help="Unique UniProt IDs to fetch")
                    st.markdown("<br>", unsafe_allow_html=True)

        # Display errors from auto-load (e.g. if previous filter settings returned 0 results)
        if auto_load_errs:
            for err in auto_load_errs:
                st.error(err)

    # 3. Fetch Sequences UI
    # Case A: We have filtered data, but no sequences yet
    if (uploaded_file or is_validated) and st.session_state['protein_df'] is None:
        st.divider()
        if is_validated:
            n_peps = st.session_state.get('peptide_count', 0)
            st.info(f"Ready to fetch sequences for {len(st.session_state['filtered_df'])} **unique** proteins (consolidated from {n_peps} total peptide rows).")
            
            # Start Button
            if not st.session_state['is_fetching']:
                if st.button("Fetch Sequences from UniProt"):
                    st.session_state['is_fetching'] = True
                    st.session_state['fetch_progress_idx'] = 0
                    st.session_state['fetch_started'] = True
                    st.session_state['fetched_seq_cache'] = {}
                    safe_rerun()
        else:
            st.info("Please validate and filter the file to enable sequence fetching.")
            st.button("Fetch Sequences from UniProt", disabled=True)

        # Fetching Loop (Chunked)
        if st.session_state['is_fetching']:
            df_all = st.session_state['filtered_df']
            total_prots = len(df_all)
            current_idx = st.session_state['fetch_progress_idx']
            BATCH_SIZE = 5  # Small batch size for responsiveness
            
            # Progress UI
            st.divider()
            st.markdown(ui.section_header("Fetching in progress", "ui:clock"), unsafe_allow_html=True)
            pbar = st.progress(min(current_idx / total_prots, 1.0))
            status_col, stop_col = st.columns([3, 1])
            
            with stop_col:
                if st.button("Stop Fetching", icon=":material/stop_circle:"):
                    st.session_state['is_fetching'] = False
                    st.warning("Fetching stopped by user. Saving partial results...")
                    time.sleep(1)
                    safe_rerun()

            # Check if done
            if current_idx >= total_prots:
                st.session_state['is_fetching'] = False
                st.success("Fetching complete!")
                time.sleep(1)
                safe_rerun()

            # Process Batch
            batch_df = df_all.iloc[current_idx : current_idx + BATCH_SIZE]
            
            # Callback for intra-batch updates (Speed & Logs)
            def batch_callback(count, speed, uid):
                # count is relative to batch
                overall = current_idx + count
                with status_col:
                    st.write(f"**Fetching:** {overall}/{total_prots} | **ID:** `{uid}`")
                    st.write(f"**Network Speed:** `{speed:.2f} KB/s`")

            # Run Batch
            batch_res, logs, cancelled, failed = proteins.fetch_sequences_batch(
                batch_df, progress_callback=batch_callback
            )
            
            # Cache Results
            if 'Sequence' in batch_res.columns:
                new_seqs = pd.Series(batch_res.Sequence.values, index=batch_res.UniProtID).to_dict()
                st.session_state['fetched_seq_cache'].update(new_seqs)
            
            # Update Index and Rerun
            st.session_state['fetch_progress_idx'] += BATCH_SIZE
            safe_rerun()

        # Finalization (When fetching is done or stopped)
        if not st.session_state['is_fetching'] and st.session_state.get('fetch_started'):
            st.session_state['fetch_started'] = False
            
            # Apply cached sequences to main dataframe
            full_df = st.session_state['filtered_df'].copy()
            full_df['Sequence'] = full_df['UniProtID'].map(st.session_state['fetched_seq_cache'])
            
            # Filter only those we successfully fetched
            final_df = full_df.dropna(subset=['Sequence'])
            del full_df
            import gc; gc.collect()
            
            if final_df.empty:
                st.error("No sequences were successfully fetched. The Protein IDs might not be valid UniProt accessions (e.g., custom genome IDs). Please use the 'Protein FASTA' upload mode instead.")
                if st.button("Try Again"):
                    st.session_state['fetched_seq_cache'] = {}
                    safe_rerun()
                st.stop()

            # Save Results
            sequences_dict = pd.Series(final_df['Sequence'].values, index=final_df['UniProtID']).to_dict()
            
            initial_peptides_dict = {}
            if 'Initial_Peptides' in final_df.columns:
                initial_peptides_dict = pd.Series(final_df['Initial_Peptides'].values, index=final_df['UniProtID']).to_dict()

            with open(PROJECT_CONFIG, 'r') as f: cfg = json.load(f)
            cfg["fetched_sequences"] = sequences_dict
            if initial_peptides_dict: cfg["initial_peptides"] = initial_peptides_dict
            with open(PROJECT_CONFIG, 'w') as f: json.dump(cfg, f, indent=4)

            st.session_state['protein_df'] = final_df
            st.session_state['fetched_seq_cache'] = {}
            safe_rerun()

    # Case B: We have the final protein dataframe
    if st.session_state['protein_df'] is not None:
        st.divider()
        
        # Try to read timestamp from project_data.json
        last_updated = ""
        if PROJECT_DATA.exists():
            try:
                with open(PROJECT_DATA, 'r') as f: pdata = json.load(f)
                if "fetch_sequences" in pdata:
                    ts = pdata["fetch_sequences"].get("timestamp", "")
                    if ts: last_updated = f" (Last Run: {ts.split('T')[0]})"
            except (FileNotFoundError, json.JSONDecodeError):
                pass

        st.success(f"Sequences Ready: {len(st.session_state['protein_df'])} proteins loaded.{last_updated}")
        
        # --- Dataset Statistics ---
        n_proteins = len(st.session_state['protein_df'])
        n_peptides = 0
        min_len = 0
        max_len = 0
        
        df_for_stats = st.session_state.get('filtered_df')
        if df_for_stats is not None and 'Initial_Peptides' in df_for_stats.columns:
            all_peps = set()
            for peps in df_for_stats['Initial_Peptides'].dropna():
                if isinstance(peps, list):
                    all_peps.update(peps)
            
            if all_peps:
                valid_peps = [str(p).strip() for p in all_peps if p is not None and str(p).strip() and str(p).lower() != 'nan']
                n_peptides = len(valid_peps)
                lengths = [len(p) for p in valid_peps]
                if lengths:
                    min_len, max_len = min(lengths), max(lengths)
        else:
            n_peptides = n_proteins
            if 'Sequence' in st.session_state['protein_df'].columns:
                lengths = st.session_state['protein_df']['Sequence'].dropna().astype(str).str.strip().apply(len)
                if not lengths.empty:
                    min_len, max_len = lengths.min(), lengths.max()

        st.markdown(ui.section_header("Dataset Statistics", "ui:chart"), unsafe_allow_html=True)
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Total Proteins", n_proteins)
        c2.metric("Unique Peptides", n_peptides)
        c3.metric("Min Peptide Length", min_len)
        c4.metric("Max Peptide Length", max_len)
        st.markdown("<br>", unsafe_allow_html=True)

        # SAVE MASTER FASTA (Required for Step 2)
        master_fasta = INTERMEDIATE_DIR / "master_proteins.fasta"
        with open(master_fasta, "w") as f:
            for _, row in st.session_state['protein_df'].iterrows():
                f.write(f">{row['UniProtID']}\n{row['Sequence']}\n")
        
        config.update_project_metadata(
            PROJECT_PATH, 
            "fetch_sequences", 
            inputs={"count": len(st.session_state['protein_df'])}, 
            outputs={"fasta_path": str(master_fasta)}
        )

        st.markdown(ui.section_header("File Status", "ui:folder"), unsafe_allow_html=True)
        show_file_info("Master Proteins FASTA", master_fasta)

        with st.expander("Re-fetch sequences", icon=":material/refresh:"):
            st.warning("This will overwrite existing sequences.")
            
            # 1. Start Button
            if not st.session_state['is_refetching']:
                if st.button("Fetch from UniProt Again"):
                    st.session_state['is_refetching'] = True
                    st.session_state['fetch_progress_idx'] = 0
                    st.session_state['refetch_started'] = True
                    st.session_state['refetch_seq_cache'] = {}
                    safe_rerun()

            # 2. Re-fetching Loop
            if st.session_state['is_refetching']:
                df_target = st.session_state.get('filtered_df')
                if df_target is None:
                    df_target = st.session_state['protein_df'].drop(columns=['Sequence'], errors='ignore')

                total_prots = len(df_target)
                current_idx = st.session_state['fetch_progress_idx']
                BATCH_SIZE = 5

                st.markdown(ui.section_header("Re-fetching in progress", "ui:clock"), unsafe_allow_html=True)
                pbar = st.progress(min(current_idx / total_prots, 1.0))
                status_col, stop_col = st.columns([3, 1])

                with stop_col:
                    if st.button("Stop", icon=":material/stop_circle:"):
                        st.session_state['is_refetching'] = False
                        st.warning("Re-fetching stopped. Saving partial results...")
                        time.sleep(1)
                        safe_rerun()

                # Check completion
                if current_idx >= total_prots:
                    st.session_state['is_refetching'] = False
                    st.success("Re-fetch complete!")
                    safe_rerun()

                # Process Batch
                batch_df = df_target.iloc[current_idx : current_idx + BATCH_SIZE]
                
                def batch_callback(count, speed, uid):
                    overall = current_idx + count
                    with status_col:
                        st.write(f"**Fetching:** {overall}/{total_prots} | **ID:** `{uid}`")
                        st.write(f"**Network Speed:** `{speed:.2f} KB/s`")

                batch_res, logs, cancelled, failed = proteins.fetch_sequences_batch(
                    batch_df, progress_callback=batch_callback
                )

                if 'Sequence' in batch_res.columns:
                    new_seqs = pd.Series(batch_res.Sequence.values, index=batch_res.UniProtID).to_dict()
                    st.session_state['refetch_seq_cache'].update(new_seqs)
                
                st.session_state['fetch_progress_idx'] += BATCH_SIZE
                safe_rerun()

            # 3. Finalize / Save (Only if we have a cache and not fetching)
            if not st.session_state['is_refetching'] and st.session_state.get('refetch_started'):
                st.session_state['refetch_started'] = False
                
                # Determine target DF again to map sequences
                df_target = st.session_state.get('filtered_df')
                if df_target is None:
                    df_target = st.session_state['protein_df'].drop(columns=['Sequence'], errors='ignore')
                
                full_df = df_target.copy()
                full_df['Sequence'] = full_df['UniProtID'].map(st.session_state['refetch_seq_cache'])
                final_df = full_df.dropna(subset=['Sequence'])
                del full_df
                import gc; gc.collect()
                
                if final_df.empty:
                    st.error("No sequences were successfully fetched. The Protein IDs might not be valid UniProt accessions.")
                    if st.button("Acknowledge"):
                        st.session_state['refetch_seq_cache'] = {}
                        safe_rerun()
                    st.stop()

                sequences_dict = pd.Series(final_df.Sequence.values, index=final_df.UniProtID).to_dict()
                
                initial_peptides_dict = {}
                if 'Initial_Peptides' in final_df.columns:
                    initial_peptides_dict = pd.Series(final_df['Initial_Peptides'].values, index=final_df['UniProtID']).to_dict()

                with open(PROJECT_CONFIG, 'r') as f: cfg = json.load(f)
                cfg["fetched_sequences"] = sequences_dict
                if initial_peptides_dict: cfg["initial_peptides"] = initial_peptides_dict
                with open(PROJECT_CONFIG, 'w') as f: json.dump(cfg, f, indent=4)

                st.session_state['protein_df'] = final_df
                # Clear cache to prevent re-saving on next reload
                st.session_state['refetch_seq_cache'] = {}
                safe_rerun()
        
        st.divider()
        _, col_proceed = st.columns([3, 2])
        with col_proceed:
            st.button("Proceed to NetMHCpan", on_click=set_step, args=("2. NetMHCpan",), use_container_width=True, icon=":material/arrow_forward:")

# ---------------------------------------------------------
# STEP 2: NetMHCpan
# ---------------------------------------------------------
elif step == "2. NetMHCpan":
    st.markdown(ui.step_header("2. NetMHCpan", "T-cell epitope discovery — MHC class I binding prediction."),
                unsafe_allow_html=True)
        
    # 1. Species Filter
    all_species = list(config.NETMHCPAN_SPECIES_ALLELES.keys())
    st.markdown("**1. Filter by Target Species (Available Alleles)**")
    selected_species = []
    sp_cols = st.columns(5)
    for i, sp in enumerate(all_species):
        allele_count = len(config.NETMHCPAN_SPECIES_ALLELES.get(sp, []))
        if sp_cols[i % 5].checkbox(f"{sp} ({allele_count})", key=f"sp_chk_{i}"):
            selected_species.append(sp)
    
    # 2. Filter Available Alleles
    available_alleles = []
    for s in selected_species:
        available_alleles.extend(config.NETMHCPAN_SPECIES_ALLELES.get(s, []))
        
    if "selected_alleles_i" not in st.session_state: st.session_state.selected_alleles_i = []
    def select_all_alleles_i(): st.session_state.selected_alleles_i = available_alleles
    def clear_all_alleles_i(): st.session_state.selected_alleles_i = []
    col_sel, col_clr, _ = st.columns([1, 1, 4])
    with col_sel: st.button("Select All Visible", on_click=select_all_alleles_i, use_container_width=True, key="mhc1_select")
    with col_clr: st.button("Clear Selection", on_click=clear_all_alleles_i, use_container_width=True, key="mhc1_clear")
    
    selected_alleles = st.multiselect("2. Select Target Alleles (MHC-I)", available_alleles, key="selected_alleles_i")
    st.markdown(f"**Selected Alleles:** `{len(selected_alleles)}`")
    
    max_cpus = os.cpu_count() or 4
    c1, c2 = st.columns(2)
    with c1: num_threads = st.slider("Number of Threads", 1, max_cpus, min(4, max_cpus), key="mhc1_threads")
    with c2: pep_length = st.slider("Peptide Max Window Size", 8, 25, 9, key="mhc1_length", help="Sequences longer than this will be chopped into sliding windows. Shorter sequences are evaluated as-is. (Default: 9)")
    
    target_fasta = PROJECT_PATH / "peptide.fasta"
    res_dir = INTERMEDIATE_DIR / "netmhcpan"
    json_out = res_dir / "netmhc_results.json"
    log_file = res_dir / "NetMHCpan.log"
    status_file = res_dir / "status.txt"
    stop_file = res_dir / "STOP"
    
    st.markdown(ui.section_header("File Status", "ui:folder"), unsafe_allow_html=True)
    show_file_info("Input Peptides", target_fasta)
    show_file_info("Result JSON", json_out)
    show_file_info("Log File", log_file)

    if (res_dir / "netmhc_out.txt").exists() and not json_out.exists():
        with st.spinner("Processing results..."):
            pipeline.process_netmhc_results(res_dir)
            st.session_state['netmhcpan_complete'] = True; safe_rerun()
    if json_out.exists(): st.session_state['netmhcpan_complete'] = True

    # Check Status
    status_content = "idle"
    if status_file.exists():
        with open(status_file, "r") as f: status_content = f.read().strip()
    
    # Parse status and check for stale PID (fixes auto-start after crash)
    is_running = False
    is_finalizing = False
    if status_content.startswith("running") or status_content.startswith("finalizing"):
        try:
            pid = int(status_content.split(":")[1])
            if pid == os.getpid():
                if status_content.startswith("running"):
                    is_running = True
                else:
                    is_finalizing = True
            else:
                status_content = "stale" # PID mismatch means server restarted
        except (ValueError, IndexError):
            status_content = "stale" # Old format or corrupted

    if status_content == "completed":
        st.session_state['netmhcpan_complete'] = True
    
    if is_running or is_finalizing:
        if is_finalizing:
            st.info("Finalizing results and generating stats...", icon=":material/hourglass_top:")
        else:
            st.info("NetMHCpan is running...", icon=":material/hourglass_top:")
        
        # Parse Progress
        parts = status_content.split(":")
        if len(parts) >= 4:
            try:
                completed = int(parts[2])
                total = int(parts[3])
                pending = total - completed
                
                parts_per_batch = parts[4] if len(parts) >= 5 else "N/A"
                
                if is_finalizing:
                    c1, c2, c3 = st.columns(3)
                    c1.metric("Total Files", total)
                    c2.metric("Processed", completed)
                    c3.metric("Pending", pending)
                else:
                    c1, c2, c3, c4 = st.columns(4)
                    c1.metric("Total Batches", total)
                    c2.metric("Parts per Batch", parts_per_batch)
                    c3.metric("Completed", completed)
                    c4.metric("Pending", pending)
                if total > 0: st.progress(completed / total)
            except ValueError: pass

        if is_running and st.button("Stop NetMHCpan", icon=":material/stop_circle:"):
            with open(stop_file, "w") as f: f.write("stop")
            st.warning("Stopping...")
        
        render_log_viewer(log_file, running=True, title="View Live Log")
        time.sleep(2)
        safe_rerun()

    elif status_content == "stale":
        st.warning("Detected interrupted run from previous session. Resetting state.")
        with open(status_file, "w") as f: f.write("stopped")
        safe_rerun()

    else:
        # Check for partial results
        partial_files = list(res_dir.glob("batch_*.json")) if res_dir.exists() else []
        has_partial = len(partial_files) > 0 and not json_out.exists()

        if has_partial:
            st.info("**Resume Analysis?**", icon=":material/history:")
            st.markdown(f"""
            We found **{len(partial_files)} completed batches** from a previous run.
            
            *   **Resume Run:** Continue processing from the last successful batch.
            *   **Start Fresh:** Delete previous results and start over.
            """)
            c_resume, c_reset = st.columns([1, 1])
            do_resume = c_resume.button("Resume Run", key="mhc1_resume", use_container_width=True, icon=":material/play_circle:")
            do_reset = c_reset.button("Start Fresh", key="mhc1_reset", use_container_width=True, icon=":material/refresh:")
            
            if do_resume or do_reset:
                if not selected_alleles: st.error("Please select at least one allele.")
                elif not target_fasta.exists(): st.error("'peptide.fasta' not found.")
                else:
                    if do_reset:
                        if res_dir.exists(): shutil.rmtree(res_dir)
                        res_dir.mkdir(parents=True, exist_ok=True)
                    
                    # Ensure clean fasta exists
                    clean_fasta = res_dir / "input_clean.fasta"
                    if not clean_fasta.exists():
                        res_dir.mkdir(parents=True, exist_ok=True)
                        if pipeline.clean_fasta_by_length(target_fasta, clean_fasta, min_length=8) == 0:
                            st.error("No valid sequences >= 8 AA found.")
                            st.stop()

                    # Start background thread
                    import threading
                    t = threading.Thread(target=run_batched_mhc, args=("NetMHCpan", clean_fasta, res_dir, selected_alleles, "human", 90, num_threads, pep_length))
                    t.start()
                    safe_rerun()
        else:
            run_btn_label = "Re-run NetMHCpan" if st.session_state.get('netmhcpan_complete') else "Run NetMHCpan"
            if st.button(run_btn_label, key="mhc1_run", icon=":material/play_arrow:"):
                if not selected_alleles: st.error("Please select at least one allele.")
                elif not target_fasta.exists(): st.error("'peptide.fasta' not found. Please complete Step 1.")
                else:
                    if res_dir.exists(): shutil.rmtree(res_dir)
                    res_dir.mkdir(parents=True, exist_ok=True)
                    
                    clean_fasta, count, _ = filter_fasta_by_length(target_fasta, res_dir, min_len=8)
                    if count == 0:
                        st.error("No valid sequences >= 8 AA found.")
                    else:
                        # Start background thread
                        import threading
                        t = threading.Thread(target=run_batched_mhc, args=("NetMHCpan", clean_fasta, res_dir, selected_alleles, "human", 90, num_threads, pep_length))
                        t.start()
                        safe_rerun()

    if st.session_state.get('netmhcpan_complete') and json_out.exists():
        # Check file size to prevent OOM during rendering
        file_size_mb = json_out.stat().st_size / (1024 * 1024)
        st.success("NetMHCpan Results Available.")
        display_netmhc_stats("netmhcpan", json_out, res_dir, parameters={"alleles": selected_alleles, "threads": num_threads, "length": pep_length})

    if not is_running:
        render_log_viewer(log_file, running=False,
                          failed=(status_content == "failed"))

    st.divider()
    _, col_proceed = st.columns([3, 2])
    with col_proceed:
        st.button("Proceed to NetMHCIIpan", on_click=set_step, args=("3. NetMHCIIpan",), use_container_width=True, icon=":material/arrow_forward:")

# ---------------------------------------------------------
# STEP 3: NetMHCIIpan
# ---------------------------------------------------------
elif step == "3. NetMHCIIpan":
    st.markdown(ui.step_header("3. NetMHCIIpan", "T-cell epitope discovery — MHC class II binding prediction."),
                unsafe_allow_html=True)
        
    # 1. Species Filter
    all_species_ii = list(config.NETMHCIIPAN_SPECIES_ALLELES.keys())
    st.markdown("**1. Filter by Target Species (Available Alleles)**")
    selected_species_ii = []
    sp_cols_ii = st.columns(5)
    for i, sp in enumerate(all_species_ii):
        allele_count = len(config.NETMHCIIPAN_SPECIES_ALLELES.get(sp, []))
        if sp_cols_ii[i % 5].checkbox(f"{sp} ({allele_count})", key=f"sp_chk_ii_{i}"):
            selected_species_ii.append(sp)

    # 2. Filter Available Alleles
    available_alleles_ii = []
    for s in selected_species_ii:
        available_alleles_ii.extend(config.NETMHCIIPAN_SPECIES_ALLELES.get(s, []))

    if "selected_alleles_ii" not in st.session_state: st.session_state.selected_alleles_ii = []
    def select_all_alleles_ii(): st.session_state.selected_alleles_ii = available_alleles_ii
    def clear_all_alleles_ii(): st.session_state.selected_alleles_ii = []
    
    col_sel, col_clr, _ = st.columns([1, 1, 4])
    with col_sel: st.button("Select All Visible", on_click=select_all_alleles_ii, use_container_width=True, key="mhc2_select")
    with col_clr: st.button("Clear Selection", on_click=clear_all_alleles_ii, use_container_width=True, key="mhc2_clear")
    
    selected_alleles_ii = st.multiselect("2. Select Target Alleles (MHC-II)", available_alleles_ii, key="selected_alleles_ii")
    st.markdown(f"**Selected Alleles:** `{len(selected_alleles_ii)}`")

    max_cpus = os.cpu_count() or 4
    c1, c2 = st.columns(2)
    with c1: num_threads_ii = st.slider("Number of Threads", 1, max_cpus, min(4, max_cpus), key="mhc2_threads")
    with c2: pep_length_ii = st.slider("Peptide Max Window Size", 13, 25, 15, key="mhc2_length", help="Sequences longer than this will be chopped into sliding windows. Shorter sequences are evaluated as-is. (Default: 15)")

    # Setup Paths
    target_fasta = PROJECT_PATH / "peptide.fasta"
    res_dir_ii = INTERMEDIATE_DIR / "netmhciipan"
    json_out_ii = res_dir_ii / "netmhc_results.json"
    log_file_ii = res_dir_ii / "NetMHCIIpan.log"
    status_file_ii = res_dir_ii / "status.txt"
    stop_file_ii = res_dir_ii / "STOP"

    st.markdown(ui.section_header("File Status", "ui:folder"), unsafe_allow_html=True)
    show_file_info("Input Peptides", target_fasta)
    show_file_info("Result JSON", json_out_ii)
    show_file_info("Log File", log_file_ii)

    # Auto-load results
    if (res_dir_ii / "netmhc_out.txt").exists() and not json_out_ii.exists():
        with st.spinner("Processing results..."):
            pipeline.process_netmhc_results(res_dir_ii)
            st.session_state['netmhciipan_complete'] = True; safe_rerun()
    if json_out_ii.exists(): st.session_state['netmhciipan_complete'] = True

    # Check Status
    status_content = "idle"
    if status_file_ii.exists():
        with open(status_file_ii, "r") as f: status_content = f.read().strip()
    
    is_running = False
    is_finalizing = False
    if status_content.startswith("running") or status_content.startswith("finalizing"):
        try:
            pid = int(status_content.split(":")[1])
            if pid == os.getpid():
                if status_content.startswith("running"):
                    is_running = True
                else:
                    is_finalizing = True
            else:
                status_content = "stale"
        except:
            status_content = "stale"

    if status_content == "completed":
        st.session_state['netmhciipan_complete'] = True

    if is_running or is_finalizing:
        if is_finalizing:
            st.info("Finalizing results and generating stats...", icon=":material/hourglass_top:")
        else:
            st.info("NetMHCIIpan is running...", icon=":material/hourglass_top:")
        
        # Parse Progress
        parts = status_content.split(":")
        if len(parts) >= 4:
            try:
                completed = int(parts[2])
                total = int(parts[3])
                pending = total - completed
                
                parts_per_batch = parts[4] if len(parts) >= 5 else "N/A"
                
                if is_finalizing:
                    c1, c2, c3 = st.columns(3)
                    c1.metric("Total Files", total)
                    c2.metric("Processed", completed)
                    c3.metric("Pending", pending)
                else:
                    c1, c2, c3, c4 = st.columns(4)
                    c1.metric("Total Batches", total)
                    c2.metric("Parts per Batch", parts_per_batch)
                    c3.metric("Completed", completed)
                    c4.metric("Pending", pending)
                if total > 0: st.progress(completed / total)
            except: pass

        if is_running and st.button("Stop NetMHCIIpan", icon=":material/stop_circle:"):
            with open(stop_file_ii, "w") as f: f.write("stop")
            st.warning("Stopping...")
        
        render_log_viewer(log_file_ii, running=True)
        time.sleep(2)
        safe_rerun()
    
    elif status_content == "stale":
        st.warning("Detected interrupted run from previous session. Resetting state.")
        with open(status_file_ii, "w") as f: f.write("stopped")
        safe_rerun()

    else:
        # Check for partial results
        partial_files = list(res_dir_ii.glob("batch_*.json")) if res_dir_ii.exists() else []
        has_partial = len(partial_files) > 0 and not json_out_ii.exists()
        
        if has_partial:
            st.info("**Resume Analysis?**", icon=":material/history:")
            st.markdown(f"""
            We found **{len(partial_files)} completed batches** from a previous run.
            
            *   **Resume Run:** Continue processing from the last successful batch.
            *   **Start Fresh:** Delete previous results and start over.
            """)
            c_resume, c_reset = st.columns([1, 1])
            do_resume = c_resume.button("Resume Run", key="mhc2_resume", use_container_width=True, icon=":material/play_circle:")
            do_reset = c_reset.button("Start Fresh", key="mhc2_reset", use_container_width=True, icon=":material/refresh:")
            
            if do_resume or do_reset:
                if not selected_alleles_ii: st.error("Please select at least one allele.")
                elif not target_fasta.exists(): st.error("'peptide.fasta' not found.")
                else:
                    if do_reset:
                        if res_dir_ii.exists(): shutil.rmtree(res_dir_ii)
                        res_dir_ii.mkdir(parents=True, exist_ok=True)
                    
                    # Ensure clean fasta exists
                    clean_fasta = res_dir_ii / "input_clean.fasta"
                    if not clean_fasta.exists():
                        res_dir_ii.mkdir(parents=True, exist_ok=True)
                        if pipeline.clean_fasta_by_length(target_fasta, clean_fasta, min_length=9) == 0:
                            st.error("No valid sequences >= 9 AA found.")
                            st.stop()

                    import threading
                    t = threading.Thread(target=run_batched_mhc, args=("NetMHCIIpan", clean_fasta, res_dir_ii, selected_alleles_ii, "human", 90, num_threads_ii, pep_length_ii))
                    t.start()
                    safe_rerun()
        else:
            run_btn_label_ii = "Re-run NetMHCIIpan" if st.session_state.get('netmhciipan_complete') else "Run NetMHCIIpan"
            if st.button(run_btn_label_ii, key="mhc2_run", icon=":material/play_arrow:"):
                if not selected_alleles_ii: st.error("Please select at least one allele.")
                elif not target_fasta.exists(): st.error("'peptide.fasta' not found. Please complete Step 1.")
                else:
                    if res_dir_ii.exists(): shutil.rmtree(res_dir_ii)
                    res_dir_ii.mkdir(parents=True, exist_ok=True)
                    
                    clean_fasta, count, _ = filter_fasta_by_length(target_fasta, res_dir_ii, min_len=9)
                    if count == 0:
                        st.error("No valid sequences >= 9 AA found.")
                    else:
                        # Start background thread
                        import threading
                        t = threading.Thread(target=run_batched_mhc, args=("NetMHCIIpan", clean_fasta, res_dir_ii, selected_alleles_ii, "human", 90, num_threads_ii, pep_length_ii))
                        t.start()
                        safe_rerun()

    if st.session_state.get('netmhciipan_complete') and json_out_ii.exists():
        file_size_mb = json_out_ii.stat().st_size / (1024 * 1024)
        st.success("NetMHCIIpan Results Available.")
        display_netmhc_stats("netmhciipan", json_out_ii, res_dir_ii, parameters={"alleles": selected_alleles_ii, "threads": num_threads_ii, "length": pep_length_ii})

    if not is_running:
        render_log_viewer(log_file_ii, running=False,
                          failed=(status_content == "failed"))

    st.divider()
    _, col_proceed = st.columns([3, 2])
    with col_proceed:
        st.button("Proceed to GibbsCluster", on_click=set_step, args=("4. GibbsCluster",), use_container_width=True, icon=":material/arrow_forward:")

# ---------------------------------------------------------
# STEP 4: GibbsCluster
# ---------------------------------------------------------
elif step == "4. GibbsCluster":
    st.markdown(ui.step_header("4. GibbsCluster", "Groups peptides by shared sequence motif."),
                unsafe_allow_html=True)

    pep_options = [f for f in ["inputs/SB_peptides.fasta", "inputs/WB_peptides.fasta", "inputs/NB_peptides.fasta", "peptide.fasta"] if (PROJECT_PATH / f).exists() or (INTERMEDIATE_DIR / f).exists()]
    if pep_options:
        selected_input = st.selectbox("Select Input Peptides:", pep_options, key="gibbs_input")
        input_fasta = INTERMEDIATE_DIR / selected_input
    else:
        input_fasta = INTERMEDIATE_DIR / "peptide.fasta"

    if not input_fasta.exists(): st.warning("Input FASTA not found. Please complete Step 1.")
    else:
        st.info(f"Using input: {input_fasta.name}")
        out_dir = INTERMEDIATE_DIR / "gibbscluster"
        log_file = out_dir / "gibbscluster.log"
        stop_file = out_dir / "STOP"
        status_file = out_dir / "status.txt"
        
        status_content, is_running = worker_status(status_file)
        is_completed = status_content.startswith("completed")
        
        st.markdown(ui.section_header("File Status", "ui:folder"), unsafe_allow_html=True)
        show_file_info("Input", input_fasta)
        show_file_info("Output Dir", out_dir)
        show_file_info("Log File", log_file)

        c1, c2 = st.columns(2)
        with c1: n_clusters = st.slider("Number of Clusters", 1, 10, 5, key="gibbs_clusters")
        with c2: motif_len = st.slider("Motif Length", 8, 20, 9, key="gibbs_len")
        
        if is_running:
            st.info("GibbsCluster is running...", icon=":material/hourglass_top:")
            if st.button("Stop GibbsCluster", icon=":material/stop_circle:"):
                with open(stop_file, "w") as f: f.write("stop")
                st.warning("Stop signal sent.")
            render_log_viewer(log_file, running=True)
            time.sleep(2); safe_rerun()
        else:
            run_btn_label_gibbs = "Re-run GibbsCluster" if is_completed else "Run GibbsCluster"
            if st.button(run_btn_label_gibbs, icon=":material/play_arrow:"):
                launch_background_worker(status_file, stop_file, gibbscluster_worker.run, peptide_file=input_fasta, output_dir=out_dir, clusters=n_clusters, motif_len=motif_len, stop_file=stop_file, log_file=log_file)
                safe_rerun()

        if is_completed:
            elapsed = status_content.split(":")[1] if ":" in status_content else "N/A"
            st.success("GibbsCluster Results Available.")
            st.caption(f"Elapsed time: {elapsed} seconds")

            # --- Show GibbsCluster Results ---
            all_out_files = sorted(list(out_dir.rglob("*.out")))
            if all_out_files:
                st.markdown("---")
                st.markdown(ui.section_header("GibbsCluster Results", "ui:cluster"), unsafe_allow_html=True)
                st.markdown("The optimal number of clusters is a suggestion. Inspect all solutions below.")

                with st.expander("Result File Status", expanded=False):
                    for f in all_out_files:
                        show_file_info(f.name, f)

                # Interactive table viewer for .ds.out files
                ds_out_files = [f for f in all_out_files if f.name.endswith(".ds.out")]
                if ds_out_files:
                    st.markdown("#### Tabular Clustering Solution")
                    file_map = {f.name: f for f in ds_out_files}
                    selected_file_name = st.selectbox("Select Solution to View:", list(file_map.keys()), key="gibbs_solution_select")

                    if selected_file_name:
                        file_path = file_map[selected_file_name]
                        try:
                            df = pd.read_csv(file_path, sep=r'\s+', comment='#', header=None)
                            std_cols = ["Gn", "Num", "Sequence", "Core", "of", "IP", "IL", "DP", "DL", "Annotation", "Self", "bgG", "bgScore", "cScore"]
                            
                            if len(df.columns) == len(std_cols):
                                df.columns = std_cols
                            elif len(df.columns) == len(std_cols) - 1:
                                df.columns = [c for c in std_cols if c != "Annotation"]
                            
                            st.dataframe(df, use_container_width=True)
                        except Exception as e:
                            st.error(f"Error parsing file: {e}")

            else:
                st.warning("GibbsCluster completed, but no result files (*.out) were found.")

            config.update_project_metadata(PROJECT_PATH, "gibbscluster", inputs={"input_file": str(input_fasta)}, outputs={"output_dir": str(out_dir)}, parameters={"clusters": n_clusters, "motif_len": motif_len, "elapsed_seconds": elapsed})
        elif status_content == "failed":
            st.error("GibbsCluster failed. Check logs.")

        if not is_running:
            render_log_viewer(log_file, running=False,
                              failed=(status_content == "failed"))

    st.divider()
    _, col_proceed = st.columns([3, 2])
    with col_proceed:
        st.button("Proceed to DeepLoc2", on_click=set_step, args=("5. DeepLoc2",), use_container_width=True, icon=":material/arrow_forward:")

# ---------------------------------------------------------
# STEP 5: DeepLoc2
# ---------------------------------------------------------
elif step == "5. DeepLoc2":
    st.markdown(ui.step_header("5. DeepLoc2", "Predicts the subcellular localisation of each candidate protein."),
                unsafe_allow_html=True)

    # --- Mandatory MHC Result Filtering ---
    mhc1_res = INTERMEDIATE_DIR / "netmhcpan" / "netmhc_results.json"
    mhc2_res = INTERMEDIATE_DIR / "netmhciipan" / "netmhc_results.json"
    mhc_results_exist = mhc1_res.exists() or mhc2_res.exists()
    
    # Check if filtered files already exist
    sb_pep = INTERMEDIATE_DIR / "inputs" / "SB_peptides.fasta"
    wb_pep = INTERMEDIATE_DIR / "inputs" / "WB_peptides.fasta"
    nb_pep = INTERMEDIATE_DIR / "inputs" / "NB_peptides.fasta"
    filtered_files_exist = sb_pep.exists() or wb_pep.exists() or nb_pep.exists()
    
    can_proceed = not mhc_results_exist or filtered_files_exist

    if mhc_results_exist and not filtered_files_exist:
        st.info("MHC prediction results found. Please generate filtered peptide/protein sets before proceeding.")
        
        with st.expander("Generate Peptide & Protein Sets from MHC Results", expanded=True):
            binding_types = st.multiselect("1. Select Binding Types to Fetch", ['Strong Binders (SB)', 'Weak Binders (WB)', 'Non-Binders (NB)'], default=['Strong Binders (SB)', 'Weak Binders (WB)', 'Non-Binders (NB)'], key="mhc_filter_types")
            
            default_sources = [src for src, path in [('NetMHCpan', mhc1_res), ('NetMHCIIpan', mhc2_res)] if path.exists()]
            mhc_sources = st.multiselect("2. Select MHC Result Source(s)", ['NetMHCpan', 'NetMHCIIpan'], default=default_sources, key="mhc_filter_sources")
            
            use_promiscuity = st.checkbox("Fetch only promiscuous binders (peptides binding to multiple alleles)", key="mhc_filter_promiscuity")
            promiscuity_threshold = 1
            if use_promiscuity:
                promiscuity_threshold = st.number_input("Minimum number of alleles a peptide must bind to:", min_value=2, value=2, step=1, key="mhc_filter_prom_thresh")

            if st.button("Generate Filtered Files", key="mhc_filter_generate"):
                if not binding_types or not mhc_sources:
                    st.error("Please select at least one binding type and one MHC source.")
                else:
                    with st.spinner("Generating filtered files..."):
                        success = generate_mhc_filtered_sets(binding_types, mhc_sources, use_promiscuity, promiscuity_threshold)
                        if success:
                            st.session_state['mhc_filtered_files_generated'] = True
                            time.sleep(1); safe_rerun()
        
        if st.session_state.get('mhc_filtered_files_generated', False):
            can_proceed = True
            
    elif mhc_results_exist and filtered_files_exist:
        st.success("MHC filtered files already exist. Proceeding to DeepLoc2...")
        
        summary_file = INTERMEDIATE_DIR / "inputs" / "mhc_filtered_summary.csv"
        if summary_file.exists():
            with st.expander("Promiscuity / binding summary", icon=":material/insights:", expanded=True):
                st.markdown("Filter the summary table to inspect peptides based on their binding strength and promiscuity.")
                
                try:
                    df_sum = pd.read_csv(summary_file)
                except Exception as e:
                    st.error(f"Could not read summary file: {e}")
                    df_sum = pd.DataFrame()

                if not df_sum.empty:
                    filter_choice = st.radio(
                        "Filter by Binding Level:",
                        ("Strong Binders (SB)", "Weak Binders (WB)", "Non-Binders (NB)"),
                        horizontal=True,
                        key="promiscuity_filter"
                    )

                    if filter_choice == "Strong Binders (SB)":
                        count_col, list_col = 'SB_Allele_Count', 'SB_Allele_List'
                    elif filter_choice == "Weak Binders (WB)":
                        count_col, list_col = 'WB_Allele_Count', 'WB_Allele_List'
                    else: # Non-Binders
                        count_col, list_col = 'NB_Allele_Count', 'NB_Allele_List'
                    
                    if count_col in df_sum.columns and list_col in df_sum.columns:
                        df_filtered = df_sum[df_sum[count_col] > 0].copy()
                        
                        if not df_filtered.empty:
                            # Sort by binding events (descending) and re-assign S.No. starting from 1
                            df_filtered = df_filtered.sort_values(by=count_col, ascending=False).reset_index(drop=True)
                            # Drop existing S.No. if present, then add fresh one
                            if 'S.No.' in df_filtered.columns:
                                df_filtered = df_filtered.drop(columns=['S.No.'])
                            df_filtered.insert(0, 'S.No.', range(1, 1 + len(df_filtered)))
                            
                            # Show the source protein alongside the peptide.
                            # Older summary files have no annotation columns, so
                            # only include the ones this file actually has.
                            display_cols = ['Peptide']
                            display_cols += [c for c in ('UniProt_ID', 'Entry_Name', 'Gene')
                                             if c in df_filtered.columns]
                            display_cols += [count_col, list_col]
                            if 'S.No.' in df_filtered.columns:
                                display_cols.insert(0, 'S.No.')

                            df_display = df_filtered[display_cols].rename(columns={count_col: 'Binding Events', list_col: 'Alleles'})
                            st.dataframe(df_display, use_container_width=True, hide_index=True)
                            if 'UniProt_ID' not in df_filtered.columns:
                                st.caption(
                                    "This summary predates the UniProt annotation. "
                                    "Re-run **Generate Filtered Files** to add "
                                    "UniProt ID, entry name, gene and description."
                                )
                        else:
                            st.info(f"No peptides found for the '{filter_choice}' category with the selected criteria.")
                    else:
                        st.warning(f"Summary file is missing required columns for '{filter_choice}'. Please regenerate the files.")

                    # Downloads: the annotated table, the matching peptide
                    # FASTA (original headers, so the accession travels with
                    # the sequence) and the proteins those peptides came from.
                    level_tag = {"Strong Binders (SB)": "SB",
                                 "Weak Binders (WB)": "WB",
                                 "Non-Binders (NB)": "NB"}[filter_choice]
                    d1, d2, d3 = st.columns(3)
                    with open(summary_file, "rb") as f:
                        d1.download_button("Summary CSV", f,
                                           file_name="mhc_binding_summary.csv",
                                           mime="text/csv", use_container_width=True, icon=":material/download:")
                    pep_fa = INTERMEDIATE_DIR / "inputs" / f"{level_tag}_peptides.fasta"
                    if pep_fa.exists():
                        with open(pep_fa, "rb") as f:
                            d2.download_button(f"{level_tag} peptides FASTA", f,
                                               file_name=pep_fa.name, mime="text/plain",
                                               icon=":material/science:",
                                               use_container_width=True)
                    else:
                        d2.caption(f"No {level_tag}_peptides.fasta yet")
                    prot_fa = INTERMEDIATE_DIR / "inputs" / f"{level_tag}_proteins.fasta"
                    if prot_fa.exists():
                        with open(prot_fa, "rb") as f:
                            d3.download_button(f"{level_tag} proteins FASTA", f,
                                               file_name=prot_fa.name, mime="text/plain",
                                               icon=":material/science:",
                                               use_container_width=True)
                    else:
                        d3.caption(f"No {level_tag}_proteins.fasta yet")
    
    # --- DeepLoc2 Execution (Conditional) ---
    if can_proceed:
        st.divider()
        st.subheader("Run DeepLoc2")

        prot_options = [f for f in ["inputs/SB_proteins.fasta", "inputs/WB_proteins.fasta", "inputs/NB_proteins.fasta", "master_proteins.fasta"] if (PROJECT_PATH / f).exists() or (INTERMEDIATE_DIR / f).exists()]
        if prot_options:
            selected_input = st.selectbox("Select Input Proteins:", prot_options, key="deeploc_input")
            input_fasta = INTERMEDIATE_DIR / selected_input
        else:
            input_fasta = INTERMEDIATE_DIR / "inputs" / "SB_proteins.fasta" if (INTERMEDIATE_DIR / "inputs" / "SB_proteins.fasta").exists() else INTERMEDIATE_DIR / "master_proteins.fasta"
    else:
        st.markdown("---"); st.markdown("Complete the MHC result filtering above to proceed.")
        input_fasta = None

    dl_model = "Fast"
    dl_plot = False
    if can_proceed:
        c_mod, c_fmt = st.columns(2)
        with c_mod:
            dl_model_display = st.selectbox("Model:", ["High-throughput (Fast)", "High-quality (Slow)"], key="dl_model")
            dl_model = "Accurate" if "Slow" in dl_model_display else "Fast"
        with c_fmt:
            dl_format_display = st.selectbox("Output format:", ["Short output (no figures)", "Long output"], key="dl_format")
            dl_plot = True if "Long" in dl_format_display else False

    deeploc_dir = INTERMEDIATE_DIR / "deeploc2"
    log_file = deeploc_dir / "deeploc2.log"
    stop_file = deeploc_dir / "STOP"
    status_file = deeploc_dir / "status.txt"
    
    status_content, is_running = worker_status(status_file)
    is_completed = status_content.startswith("completed")

    st.markdown(ui.section_header("File Status", "ui:folder"), unsafe_allow_html=True)
    if input_fasta: show_file_info("Input", input_fasta)
    show_file_info("Output Dir", deeploc_dir)
    show_file_info("Log File", log_file)

    if can_proceed:
        if is_running:
            st.info("DeepLoc2 is running...", icon=":material/hourglass_top:")
            if st.button("Stop DeepLoc2", icon=":material/stop_circle:"):
                with open(stop_file, "w") as f: f.write("stop")
                st.warning("Stop signal sent.")
            render_log_viewer(log_file, running=True)
            time.sleep(2); safe_rerun()
        else:
            run_label = "Re-run DeepLoc2" if is_completed else "Run DeepLoc2"
            if st.button(run_label, disabled=(not input_fasta or not input_fasta.exists()), icon=":material/play_arrow:"):
                launch_background_worker(status_file, stop_file, deeploc_worker.run, fasta_path=input_fasta, output_dir=deeploc_dir, model=dl_model, plot=dl_plot, log_file=log_file)
                safe_rerun()

        if is_completed:
            elapsed = status_content.split(":")[1] if ":" in status_content else "N/A"
            st.success("DeepLoc2 Results Available.")
            st.caption(f"Elapsed time: {elapsed} seconds")
            res_file = deeploc_dir / "results.csv"
            show_file_info("Output CSV", res_file)
            if res_file.exists():
                try:
                    # Read CSV file (comma-separated)
                    df = pd.read_csv(res_file)
                    
                    # --- Statistical Summary ---
                    st.info("**Result Summary:**", icon=":material/insights:")
                    
                    # Define all possible localizations and membrane types
                    all_localizations = ['Cytoplasm', 'Nucleus', 'Extracellular', 'Cell membrane', 
                                         'Mitochondrion', 'Plastid', 'Endoplasmic reticulum', 
                                         'Lysosome/Vacuole', 'Golgi apparatus', 'Peroxisome']
                    all_membrane_types = ['Peripheral', 'Transmembrane', 'Lipid anchor', 'Soluble']
                    
                    # Count each localization from the Localizations column
                    loc_counts = {loc: 0 for loc in all_localizations}
                    for locs in df['Localizations'].dropna():
                        for loc in all_localizations:
                            if loc in str(locs):
                                loc_counts[loc] += 1
                    
                    # Count each membrane type from the Membrane types column
                    mem_counts = {mt: 0 for mt in all_membrane_types}
                    for mtypes in df['Membrane types'].dropna():
                        for mt in all_membrane_types:
                            if mt in str(mtypes):
                                mem_counts[mt] += 1
                    
                    # Display localization counts
                    st.markdown("**Localizations:**")
                    cols = st.columns(5)
                    for i, (loc, count) in enumerate(loc_counts.items()):
                        cols[i % 5].metric(loc, count)
                    
                    # Display membrane type counts
                    st.markdown("**Membrane Types:**")
                    cols2 = st.columns(4)
                    for i, (mt, count) in enumerate(mem_counts.items()):
                        cols2[i % 4].metric(mt, count)
                    
                    # --- Detailed Results Table ---
                    st.markdown("---")
                    st.markdown(ui.section_header("Detailed Results", "ui:list"), unsafe_allow_html=True)
                    
                    # Add Sr.no. column
                    df_display = df.copy()
                    df_display.insert(0, 'Sr.no.', range(1, 1 + len(df_display)))
                    
                    # Select only the key columns for display
                    display_cols = ['Sr.no.', 'Protein_ID', 'Localizations', 'Signals', 'Membrane types']
                    df_display = df_display[display_cols]
                    
                    st.dataframe(df_display, use_container_width=True, hide_index=True)
                    
                    config.update_project_metadata(PROJECT_PATH, "deeploc2",
                        inputs={"input_file": str(input_fasta)},
                        outputs={"output_csv": str(res_file)},
                        parameters={"elapsed_seconds": elapsed, "model": dl_model, "plot": dl_plot, "stats": {**loc_counts, **mem_counts}}
                    )
                except Exception as e:
                    import traceback
                    st.error(f"Error reading results: {e}")
                    st.code(traceback.format_exc())
        elif status_content == "failed":
            st.error("DeepLoc2 failed. Check logs.")

    # --- Filter Proteins by Localization/Membrane Type ---
    if is_completed and res_file.exists():
        st.markdown("---")
        st.markdown(ui.section_header("Filter Proteins for Vaxign-ML", "ui:dna"), unsafe_allow_html=True)
        st.markdown("Select localization and membrane type criteria to extract specific proteins:")
        
        # Define options
        all_localizations = ['Cytoplasm', 'Nucleus', 'Extracellular', 'Cell membrane', 
                             'Mitochondrion', 'Plastid', 'Endoplasmic reticulum', 
                             'Lysosome/Vacuole', 'Golgi apparatus', 'Peroxisome']
        all_membrane_types = ['Peripheral', 'Transmembrane', 'Lipid anchor', 'Soluble']
        
        col1, col2 = st.columns(2)
        with col1:
            st.markdown("**Localizations:**")
            selected_locs = st.multiselect(
                "Select localizations (leave empty to select all):",
                all_localizations,
                key="filter_locs"
            )
        with col2:
            st.markdown("**Membrane Types:**")
            selected_mems = st.multiselect(
                "Select membrane types (leave empty to select all):",
                all_membrane_types,
                key="filter_mems"
            )
        
        # Filter mode: AND (both criteria must match) OR (either criteria matches)
        filter_mode = st.radio(
            "Filter Mode:",
            ["AND (match both localization AND membrane type)", "OR (match either localization OR membrane type)"],
            horizontal=True,
            key="filter_mode"
        )
        
        if st.button("Extract Filtered Proteins", key="extract_filtered_proteins", icon=":material/download:"):
            try:
                df = pd.read_csv(res_file)
                
                # Filter by localization
                if selected_locs:
                    mask_loc = df['Localizations'].apply(
                        lambda x: any(loc in str(x) for loc in selected_locs) if pd.notna(x) else False
                    )
                else:
                    mask_loc = pd.Series([True] * len(df), index=df.index)
                
                # Filter by membrane type
                if selected_mems:
                    mask_mem = df['Membrane types'].apply(
                        lambda x: any(mem in str(x) for mem in selected_mems) if pd.notna(x) else False
                    )
                else:
                    mask_mem = pd.Series([True] * len(df), index=df.index)
                
                # Combine filters based on mode
                if "AND" in filter_mode:
                    df_filtered = df[mask_loc & mask_mem].copy()
                else:
                    df_filtered = df[mask_loc | mask_mem].copy()
                
                if not df_filtered.empty:
                    # Get protein IDs
                    protein_ids = df_filtered['Protein_ID'].tolist()
                    
                    # Extract proteins from master_proteins.fasta
                    master_fasta = INTERMEDIATE_DIR / "master_proteins.fasta"
                    filtered_proteins_fasta = INTERMEDIATE_DIR / "inputs" / "deeploc_filtered_proteins.fasta"
                    
                    count = 0
                    with open(filtered_proteins_fasta, 'w') as out_f:
                        if master_fasta.exists():
                            with open(master_fasta, 'r') as in_f:
                                pid, seq = None, []
                                for line in in_f:
                                    line = line.strip()
                                    if line.startswith(">"):
                                        if pid and pid in protein_ids:
                                            out_f.write(f">{pid}\n{''.join(seq)}\n")
                                            count += 1
                                        pid = line[1:].split()[0]
                                        seq = []
                                    else:
                                        seq.append(line)
                                # Last entry
                                if pid and pid in protein_ids:
                                    out_f.write(f">{pid}\n{''.join(seq)}\n")
                                    count += 1
                        else:
                            st.error("master_proteins.fasta not found!")
                            count = -1
                    
                    if count > 0:
                        st.success(f"Extracted {count} proteins to `inputs/deeploc_filtered_proteins.fasta`")
                        # Save filter choices to metadata
                        config.update_project_metadata(PROJECT_PATH, "deeploc_filter",
                            inputs={"source_file": str(res_file), "master_fasta": str(master_fasta)},
                            outputs={"filtered_fasta": str(filtered_proteins_fasta)},
                            parameters={
                                "selected_localizations": selected_locs,
                                "selected_membrane_types": selected_mems,
                                "filter_mode": filter_mode,
                                "extracted_count": count
                            }
                        )
                    else:
                        st.warning("No proteins matched the selected criteria.")
                else:
                    st.warning("No proteins matched the selected criteria.")
            except Exception as e:
                st.error(f"Error extracting proteins: {e}")

    if not is_running:
        render_log_viewer(log_file, running=False,
                          failed=(status_content == "failed"))

    st.divider()
    _, col_proceed = st.columns([3, 2])
    with col_proceed:
        st.button("Proceed to DeepTMHMM", on_click=set_step, args=("6. DeepTMHMM",), use_container_width=True, icon=":material/arrow_forward:")

# ---------------------------------------------------------
# STEP 6: DeepTMHMM
# ---------------------------------------------------------
elif step == "6. DeepTMHMM":
    st.markdown(ui.step_header("6. DeepTMHMM", "Predicts transmembrane regions and signal peptides."),
                unsafe_allow_html=True)

    st.subheader("Run Prediction")
    prot_options = [f for f in ["inputs/deeploc_filtered_proteins.fasta", "inputs/safe_proteins.fasta", "inputs/SB_proteins.fasta", "inputs/WB_proteins.fasta", "inputs/NB_proteins.fasta", "master_proteins.fasta"] if (PROJECT_PATH / f).exists() or (INTERMEDIATE_DIR / f).exists()]
    if prot_options:
        selected_input = st.selectbox("Select Input Proteins:", prot_options, key="tmhmm_input")
        input_fasta = INTERMEDIATE_DIR / selected_input
    else:
        input_fasta = INTERMEDIATE_DIR / "master_proteins.fasta"

    tmhmm_dir = INTERMEDIATE_DIR / "deeptmhmm"
    log_file = tmhmm_dir / "deeptmhmm" / "deeptmhmm.log"
    results_file = tmhmm_dir / "deeptmhmm" / "result.json"
    status_file = tmhmm_dir / "status.txt"

    status_content, is_running = worker_status(status_file)
    is_completed = status_content.startswith("completed")

    st.markdown(ui.section_header("File Status", "ui:folder"), unsafe_allow_html=True)
    show_file_info("Input FASTA", input_fasta)
    show_file_info("Log File", log_file)

    # DeepTMHMM can run either on BioLib's servers or, through the same
    # pybiolib app, under the local Docker daemon. The two give identical
    # predictions but have opposite costs, so this is the user's call rather
    # than ours -- and in cloud mode the sequences leave the machine, which has
    # to be said plainly instead of happening as a side effect of pressing Run.
    st.markdown(ui.section_header("Where to run", "ui:globe"), unsafe_allow_html=True)

    # While a job is in flight the radio must not imply the running job's mode,
    # so read it back from the log the backend writes rather than from session
    # state, which a browser refresh would silently reset.
    logged_mode = None
    if log_file.exists():
        try:
            head = log_file.read_text(errors="replace")[:4000]
            if "DeepTMHMM (local Docker)" in head:
                logged_mode = "local"
            elif "DeepTMHMM (BioLib cloud)" in head:
                logged_mode = "cloud"
        except Exception:
            pass
    running_mode = logged_mode if is_running else None

    mode_label = st.radio(
        "Execution mode",
        ["Cloud (BioLib servers)", "Local (Docker on this machine)"],
        horizontal=True,
        key="tmhmm_mode",
        disabled=is_running,
        help="Both modes run the same DTU/DeepTMHMM app and give the same "
             "predictions. Cloud is far faster but uploads your sequences; "
             "local keeps them here but is CPU-only and much slower, and the "
             "first local run downloads a ~7.7 GB image."
    )
    machine = "local" if "Local" in mode_label else "cloud"

    with st.expander("How the two modes compare (measured on this project)"):
        st.markdown(
            "| | Cloud | Local |\n"
            "|---|---|---|\n"
            "| Sequences leave this machine | **Yes** | No |\n"
            "| Data moved per run | ~1.4 KB down, <1 KB up | none |\n"
            "| One-time download | none | **~7.7 GB** |\n"
            "| Needs network every run | **Yes** | No (app metadata only) |\n"
            "| Queue wait | 3-8 min typical | none |\n"
            "| Prediction speed | fast (GPU-backed) | ~150x slower, CPU-only |\n"
            "| Needs Docker | No | **Yes** |\n"
        )
        st.caption(
            "Figures measured on this project, not estimated. Cloud transfers "
            "kilobytes per run, so a slow connection barely affects it — the "
            "queue wait is latency, not bandwidth. Local front-loads the whole "
            "network cost into one image pull (~10 min at ~106 Mbps here, "
            "~1.7 h on a 10 Mbps link) and then needs no per-run transfer. "
            "Predictions were byte-identical between the two modes."
        )

    docker_ok, docker_reason, image_present, image_size = (True, "", False, None)

    if machine == "cloud":
        st.warning(
            "**This mode sends your sequences to a third party.** The "
            "selected FASTA is uploaded to BioLib's servers (`DTU/DeepTMHMM`) "
            "and processed there. Do not use it for sequences you may not share "
            "externally — switch to local mode instead."
        )
    else:
        docker_ok, docker_reason, image_present, image_size = deeptmhmm_local_readiness()
        if not docker_ok:
            st.error(
                f"Local mode needs a reachable Docker daemon, and this machine "
                f"has none: {docker_reason}"
            )
            st.caption(
                "Start Docker (or add your user to the `docker` group), or use cloud mode."
            )
        elif image_present:
            st.success(
                f"Local mode ready, and the DeepTMHMM app image is already here"
                f"{f' ({image_size})' if image_size else ''} — this run downloads nothing."
            )
        else:
            st.info(
                f"Local mode ready ({docker_reason}). The app image is not on this "
                "machine yet, so **this run will first download ~7.7 GB** and needs "
                "roughly twice that free in Docker's storage directory while it unpacks. "
                "Later runs reuse it."
            )
        st.caption(
            "Nothing but app metadata leaves this machine in local mode. Prediction "
            "is CPU-only; allow tens of minutes for a large FASTA."
        )

    if not input_fasta.exists():
        st.info("Please generate a protein FASTA in an earlier step to run DeepTMHMM.")
    else:
        # Consent is asked for only where there is something to consent to.
        if machine == "cloud":
            consent = st.checkbox(
                "I understand these sequences will be uploaded to BioLib and want to continue",
                key="tmhmm_cloud_consent"
            )
            blocked_reason = None if consent else "Tick the box above to enable the run."
        else:
            consent = True
            blocked_reason = None if docker_ok else "Docker is not available, so local mode cannot run."

        tmhmm_dir.mkdir(parents=True, exist_ok=True)
        stop_file = tmhmm_dir / "STOP"

        if is_running:
            if running_mode == "local":
                st.info("DeepTMHMM is running locally. CPU-only prediction is slow;"
                        " a first run is also pulling a ~7.7 GB image.", icon=":material/hourglass_top:")
            elif running_mode == "cloud":
                st.info("DeepTMHMM is running in the BioLib cloud."
                        " Queue waits of several minutes are normal.", icon=":material/hourglass_top:")
            else:
                st.info("DeepTMHMM is running.", icon=":material/hourglass_top:")
            if st.button("Stop DeepTMHMM", icon=":material/stop_circle:"):
                with open(stop_file, "w") as f: f.write("stop")
                st.warning("Stop signal sent.")
                if running_mode == "cloud":
                    st.caption("Note: this stops waiting locally. BioLib goes on running the"
                               " remote job to completion.")
            render_log_viewer(log_file, running=True)
            time.sleep(2); safe_rerun()
        else:
            run_label = "Re-run DeepTMHMM" if is_completed else "Run DeepTMHMM"
            if machine == "local":
                run_label += " (local)"
            if st.button(run_label, disabled=blocked_reason is not None, icon=":material/play_arrow:"):
                filtered_fasta, valid_count, total_count = filter_fasta_by_length(input_fasta, tmhmm_dir)
                if valid_count == 0:
                    st.error(f"No usable sequences in `{input_fasta.name}`.")
                else:
                    verb = "Processing" if machine == "local" else "Submitting"
                    st.caption(f"{verb} {valid_count} of {total_count} sequences."
                               f" Runtime scales with this count.")
                    # Cloud mode is the only path that sends sequence data off
                    # this machine, so it is recorded as a data event and not
                    # merely as a step start.
                    if machine == "cloud":
                        veda_log.data_event(
                            "cloud_submit", destination="BioLib DTU/DeepTMHMM",
                            sequences=valid_count, source_file=str(input_fasta.name)
                        )
                    else:
                        veda_log.data_event(
                            "local_run", tool="DeepTMHMM", sequences=valid_count
                        )
                    launch_background_worker(
                        status_file, stop_file, pipeline.run_deeptmhmm,
                        fasta_file=filtered_fasta, stop_file=stop_file, machine=machine
                    )
                    safe_rerun()
            if blocked_reason:
                st.caption(blocked_reason)

        if is_completed:
            elapsed = status_content.split(":")[1] if ":" in status_content else "N/A"
            st.success("DeepTMHMM Results Available.")
            mode_note = {"local": " · ran locally", "cloud": " · ran in the BioLib cloud"}.get(logged_mode, "")
            st.caption(f"Elapsed time: {elapsed} seconds{mode_note}")
            show_file_info("Result JSON", results_file)
            if results_file.exists():
                try:
                    tm_df = parsers.parse_deeptmhmm_results(results_file)
                    n_tm = int(tm_df["Class"].isin(["TM", "SP+TM"]).sum()) if not tm_df.empty else 0
                    config.update_project_metadata(PROJECT_PATH, "deeptmhmm",
                        inputs={"input_file": str(input_fasta)}, outputs={"result_file": str(results_file)},
                        parameters={"elapsed_seconds": elapsed, "proteins": len(tm_df), "membrane_spanning": n_tm,
                                    # from the log, not the radio: the radio may
                                    # have been moved since this result was made.
                                    "mode": logged_mode or "unknown"}
                    )
                except Exception:
                    pass
            ui_logic.render_deeptmhmm_results(results_file)
        elif status_content == "failed":
            st.error("DeepTMHMM failed. Check logs.")
            if log_file.exists():
                with st.expander("Logs", expanded=True):
                    with open(log_file, "r") as f: st.code("".join(f.readlines()[-60:]))
        elif status_content == "stopped":
            st.warning("The last DeepTMHMM run was stopped.")

    if not is_running:
        render_log_viewer(log_file, running=False,
                          failed=(status_content == "failed"))

    st.divider()
    _, col_proceed = st.columns([3, 2])
    with col_proceed:
        st.button("Proceed to Vaxign-ML", on_click=set_step, args=("7. Vaxign-ML",), use_container_width=True, icon=":material/arrow_forward:")

# ---------------------------------------------------------
# STEP 7: Vaxign-ML
# ---------------------------------------------------------
elif step == "7. Vaxign-ML":
    st.markdown(ui.step_header("7. Vaxign-ML", "Scores candidate proteins for protective antigenicity."),
                unsafe_allow_html=True)

    st.subheader("Run Vaxign-ML")
    
    prot_options = [f for f in ["inputs/deeploc_filtered_proteins.fasta", "inputs/SB_proteins.fasta", "inputs/WB_proteins.fasta", "inputs/NB_proteins.fasta", "master_proteins.fasta"] if (PROJECT_PATH / f).exists() or (INTERMEDIATE_DIR / f).exists()]
    if prot_options:
        selected_input = st.selectbox("Select Input Proteins:", prot_options, key="vaxign_input")
        input_fasta = INTERMEDIATE_DIR / selected_input
    else:
        input_fasta = INTERMEDIATE_DIR / "inputs" / "deeploc_filtered_proteins.fasta" if (INTERMEDIATE_DIR / "inputs" / "deeploc_filtered_proteins.fasta").exists() else INTERMEDIATE_DIR / "master_proteins.fasta"
    
    if not input_fasta.exists():
        st.warning("Input FASTA not found. Please run an earlier step to generate filtered protein files.")
    else:
        st.info(f"Using input: `{input_fasta.name}`")
        
        try:
            found_ambiguous = set()
            with open(input_fasta, 'r') as f:
                for line in f:
                    if not line.startswith(">"):
                        line = line.upper()
                        for aa in ['U', 'B', 'Z', 'J', 'X', 'O']:
                            if aa in line:
                                found_ambiguous.add(aa)
            if found_ambiguous:
                st.warning(f"**Sanitization Notice:** Found non-standard amino acids (**{', '.join(sorted(found_ambiguous))}**) in `{input_fasta.name}`. They will be automatically replaced with standard equivalents (e.g. U → C, X → A) during the run to prevent Vaxign-ML errors.")
        except Exception:
            pass

        organism_selection = st.radio("Select Organism Type:", ["Gram-positive Bacteria (gram+)", "Gram-negative Bacteria (gram-)", "Virus (virus)"])
        sudo_password = st.text_input("Sudo Password (for Docker permissions):", type="password")

        vaxign_dir = INTERMEDIATE_DIR / "vaxign"
        log_file = vaxign_dir / "vaxign.log"
        stop_file = vaxign_dir / "STOP"
        status_file = vaxign_dir / "status.txt"
        
        expected_result = vaxign_dir / f"{input_fasta.stem}.result.tsv" if input_fasta else None
        
        status_content, is_running = worker_status(status_file)
        is_completed = status_content.startswith("completed")
        
        st.markdown(ui.section_header("File Status", "ui:folder"), unsafe_allow_html=True)
        show_file_info("Input", input_fasta)
        show_file_info("Output Dir", vaxign_dir)
        show_file_info("Log File", log_file)

        if is_running:
            st.info("Vaxign-ML is running...", icon=":material/hourglass_top:")
            if st.button("Stop Vaxign-ML", icon=":material/stop_circle:"):
                with open(stop_file, "w") as f: f.write("stop")
                st.warning("Stop signal sent.")
            render_log_viewer(log_file, running=True)
            time.sleep(2); safe_rerun()
        else:
            run_label = "Re-run Vaxign-ML" if is_completed else "Run Vaxign-ML"
            if st.button(run_label, icon=":material/play_arrow:"):
                org_flag = {"Gram-positive": "g+", "Gram-negative": "g-"}.get(organism_selection.split(" ")[0], "virus")
                launch_background_worker(status_file, stop_file, vaxign_worker.run, fasta_path=input_fasta, output_dir=vaxign_dir, organism_type=org_flag, sudo_password=sudo_password if sudo_password else None, progress_callback=None, log_file=log_file, threads=15)
                safe_rerun()

        if is_completed:
            elapsed = status_content.split(":")[1] if ":" in status_content else "N/A"
            st.success("Vaxign-ML Results Available.")
            st.caption(f"Elapsed time: {elapsed} seconds")
            show_file_info("Result File", expected_result)
            if expected_result and expected_result.exists():
                try:
                    df = pd.read_csv(expected_result, sep='\t')
                    df.columns = df.columns.str.strip().str.lower()
                    if 'prediction' in df.columns:
                        df['prediction'] = pd.to_numeric(df['prediction'], errors='coerce').fillna(0)
                        n_protective = (df['prediction'] == 1).sum()
                        st.info(f"**Result Summary:** Found {n_protective} Protective Antigens out of {len(df)} candidates.", icon=":material/insights:")
                        
                        # --- Filter Protective Antigens and Extract Peptides ---
                        st.markdown("---")
                        st.markdown(ui.section_header("Extract SB Peptides from Protective Antigens", "ui:dna"), unsafe_allow_html=True)
                        st.markdown("Filter proteins with prediction=1 and extract their peptides that are Strong Binders (SB) from NetMHC.")
                        
                        protective_proteins = df[df['prediction'] == 1]['sample'].tolist() if 'sample' in df.columns else []
                        
                        if protective_proteins:
                            st.write(f"Found {len(protective_proteins)} protective proteins (prediction=1)")
                            
                            # Extract peptides from these proteins
                            master_pep_fasta = INTERMEDIATE_DIR / "master_peptides.fasta"
                            sb_pep_fasta = INTERMEDIATE_DIR / "inputs" / "SB_peptides.fasta"
                            output_pep_fasta = INTERMEDIATE_DIR / "inputs" / "vaxign_sb_peptides.fasta"
                            
                            # Get SB peptides set - also track which protein they belong to and preserve original headers
                            sb_peptides = set()  # peptide sequence -> protein_id mapping
                            sb_pep_to_protein = {}  # peptide sequence -> protein ID
                            sb_pep_headers = {}  # peptide sequence -> original header
                            if sb_pep_fasta.exists():
                                with open(sb_pep_fasta, 'r') as f:
                                    curr_pep = None
                                    curr_protein = None
                                    curr_header = None
                                    for line in f:
                                        line = line.strip()
                                        if line.startswith(">"):
                                            # Parse header like: >sp|P0DQD2|INLB_LISMOpep1
                                            curr_header = line[1:]  # Keep full header without >
                                            parts = line[1:].split('|')
                                            if len(parts) >= 2:
                                                curr_protein = parts[1]  # Get protein ID (second field)
                                            curr_pep = None
                                        else:
                                            if curr_pep is None and curr_protein:
                                                curr_pep = line
                                                sb_peptides.add(curr_pep)
                                                sb_pep_to_protein[curr_pep] = curr_protein
                                                sb_pep_headers[curr_pep] = curr_header
                                    if curr_pep and curr_protein:
                                        sb_peptides.add(curr_pep)
                                        sb_pep_to_protein[curr_pep] = curr_protein
                                        sb_pep_headers[curr_pep] = curr_header
                            
                            # Extract peptides from SB_peptides.fasta that belong to protective proteins
                            # Use the mapping we already built from SB_peptides.fasta
                            extracted_peptides = set()
                            for pep, prot in sb_pep_to_protein.items():
                                if prot in protective_proteins:
                                    extracted_peptides.add(pep)
                            
                            # Write output file with original headers
                            if extracted_peptides:
                                with open(output_pep_fasta, 'w') as f:
                                    for pep in sorted(extracted_peptides):
                                        header = sb_pep_headers.get(pep, f"peptide_{pep}")
                                        f.write(f">{header}\n{pep}\n")
                                st.success(f"Extracted {len(extracted_peptides)} SB peptides from {len(protective_proteins)} protective proteins -> `inputs/vaxign_sb_peptides.fasta`")
                                
                                # Save to metadata
                                config.update_project_metadata(PROJECT_PATH, "vaxign_sb_extraction",
                                    inputs={"vaxign_result": str(expected_result), "sb_peptides": str(sb_pep_fasta)},
                                    outputs={"extracted_peptides": str(output_pep_fasta)},
                                    parameters={"protective_proteins_count": len(protective_proteins), "extracted_peptides_count": len(extracted_peptides)}
                                )
                            else:
                                st.warning("No SB peptides found in protective proteins. This may indicate that the SB peptides do not belong to the protective proteins.")
                        else:
                            st.warning("No proteins with prediction=1 found.")
                        
                        org_flag = {"Gram-positive": "g+", "Gram-negative": "g-"}.get(organism_selection.split(" ")[0], "virus")
                        config.update_project_metadata(PROJECT_PATH, "vaxign_ml",
                            inputs={"input_file": str(input_fasta)}, outputs={"output_file": str(expected_result)},
                            parameters={"organism": org_flag, "elapsed_seconds": elapsed, "protective_count": int(n_protective)}
                        )
                except Exception as e:
                    import traceback
                    st.error(f"Error processing results: {e}")
                    st.code(traceback.format_exc())
        elif status_content == "failed":
            st.error("Vaxign-ML failed. Check logs.")

        if not is_running:
            render_log_viewer(log_file, running=False,
                              failed=(status_content == "failed"))

    st.divider()
    _, col_proceed = st.columns([3, 1])
    with col_proceed:
        st.button("Proceed to AlgPred", on_click=set_step, args=("8. AlgPred",), use_container_width=True, icon=":material/arrow_forward:")

# ---------------------------------------------------------
# STEP 8: AlgPred
# ---------------------------------------------------------
elif step == "8. AlgPred":
    st.markdown(ui.step_header("8. AlgPred", "Flags candidates that are likely allergens."),
                unsafe_allow_html=True)

    # --- File Status ---
    # Use vaxign_sb_peptides.fasta as default (generated after Vaxign-ML with SB peptides from protective antigens)
    pep_options = [f for f in ["inputs/vaxign_sb_peptides.fasta", "inputs/vaxign_peptides.fasta", "inputs/SB_peptides.fasta", "inputs/WB_peptides.fasta", "inputs/NB_peptides.fasta", "peptide.fasta"] if (PROJECT_PATH / f).exists() or (INTERMEDIATE_DIR / f).exists()]
    if pep_options:
        selected_input = st.selectbox("Select Input Peptides:", pep_options, key="algpred_input")
        input_fasta = INTERMEDIATE_DIR / selected_input
    else:
        input_fasta = INTERMEDIATE_DIR / "inputs" / "vaxign_sb_peptides.fasta"

    st.markdown(ui.section_header("File Status", "ui:folder"), unsafe_allow_html=True)
    alg_dir = INTERMEDIATE_DIR / "algpred"
    results_file = alg_dir / "algpred" / "algpred_results.csv"
    log_file = alg_dir / "algpred" / "algpred.log"
    status_file = alg_dir / "status.txt"
    
    status_content, is_running = worker_status(status_file)
    is_completed = status_content.startswith("completed")

    show_file_info("Input FASTA", input_fasta)
    show_file_info("Log File", log_file)

    # --- Safety Tool Execution ---
    st.subheader("Run Predictions")
    
    if not input_fasta.exists():
        st.info("Please generate the input FASTA file above to run safety checks.")
    else:
        col1, col2 = st.columns(2)
        with col1: threshold = st.slider("Threshold (Higher = More Specific)", 0.1, 1.0, 0.3, key="alg_thresh")
        with col2: model_type = st.selectbox("Model Type", [2, 1], format_func=lambda x: "Hybrid (BLAST+ARPs)" if x == 2 else "AAC (Fast)", key="alg_model")
        
        alg_dir.mkdir(parents=True, exist_ok=True)
        stop_file = alg_dir / "STOP"

        if is_running:
            st.info("AlgPred 2.0 is running...", icon=":material/hourglass_top:")
            if st.button("Stop AlgPred", icon=":material/stop_circle:"):
                with open(stop_file, "w") as f: f.write("stop")
                st.warning("Stop signal sent.")
            render_log_viewer(log_file, running=True)
            time.sleep(2); safe_rerun()
        else:
            run_label = "Re-run AlgPred 2.0" if is_completed else "Run AlgPred 2.0"
            if st.button(run_label, icon=":material/play_arrow:"):
                # Filter peptides (AlgPred generally handles >4 AA)
                filtered_fasta, valid_count, _ = filter_fasta_by_length(input_fasta, alg_dir, min_len=5)
                if valid_count == 0: st.error("No valid peptides (>4 AA) found.")
                else:
                    launch_background_worker(status_file, stop_file, pipeline.run_algpred, fasta_file=filtered_fasta, threshold=threshold, model=model_type)
                    safe_rerun()

        if is_completed:
            elapsed = status_content.split(":")[1] if ":" in status_content else "N/A"
            st.success("AlgPred Results Available.")
            st.caption(f"Elapsed time: {elapsed} seconds")
            show_file_info("Result CSV", results_file)
            if results_file.exists():
                try:
                    import csv
                    total, n_safe = 0, 0
                    with open(results_file, 'r') as f:
                        reader = csv.DictReader(f)
                        for row in reader:
                            total += 1
                            if row.get('Prediction') == 'Non-Allergen': n_safe += 1
                    st.info(f"**Result Summary:** Found {n_safe} Non-Allergenic peptides (Safe) out of {total}.", icon=":material/insights:")
                    config.update_project_metadata(PROJECT_PATH, "algpred",
                        inputs={"input_file": str(input_fasta)}, outputs={"result_file": str(results_file)},
                        parameters={"threshold": threshold, "model": model_type, "elapsed_seconds": elapsed, "safe_count": n_safe}
                    )
                except: pass
        elif status_content == "failed":
            st.error("AlgPred failed. Check logs.")

    if not is_running:
        render_log_viewer(log_file, running=False,
                          failed=(status_content == "failed"))

    st.divider()
    _, col_proceed = st.columns([3, 2])
    with col_proceed:
        st.button("Proceed to ToxinPred", on_click=set_step, args=("9. ToxinPred",), use_container_width=True, icon=":material/arrow_forward:")

# ---------------------------------------------------------
# STEP 9: ToxinPred
# ---------------------------------------------------------
elif step == "9. ToxinPred":
    st.markdown(ui.step_header("9. ToxinPred", "Flags candidates that are likely toxic."),
                unsafe_allow_html=True)
    
    pep_options = [f for f in ["inputs/vaxign_sb_peptides.fasta", "inputs/vaxign_peptides.fasta", "inputs/SB_peptides.fasta", "inputs/WB_peptides.fasta", "inputs/NB_peptides.fasta", "peptide.fasta"] if (PROJECT_PATH / f).exists() or (INTERMEDIATE_DIR / f).exists()]
    if pep_options:
        selected_input = st.selectbox("Select Input Peptides:", pep_options, key="toxinpred_input")
        input_fasta = INTERMEDIATE_DIR / selected_input
    else:
        input_fasta = INTERMEDIATE_DIR / "vaxign_peptides.fasta"

    tox_dir = INTERMEDIATE_DIR / "toxinpred"
    log_file = tox_dir / "toxinpred" / "toxinpred.log"
    results_file = tox_dir / "toxinpred" / "toxinpred_results.csv"
    status_file = tox_dir / "status.txt"

    status_content, is_running = worker_status(status_file)
    is_completed = status_content.startswith("completed")

    st.markdown(ui.section_header("File Status", "ui:folder"), unsafe_allow_html=True)
    show_file_info("Input FASTA", input_fasta)
    show_file_info("Log File", log_file)

    if not input_fasta.exists():
        st.warning("Input FASTA not found. Please run an earlier step to generate it.")
    else:
        col1, col2 = st.columns(2)
        with col1: threshold = st.slider("Threshold", 0.0, 1.0, 0.6, help="Score is proportional to toxic potential.", key="tox_thresh")
        with col2: model_type = st.selectbox("Model Type", [1, 2], format_func=lambda x: "Model 1: AAC based RF" if x == 1 else "Model 2: Hybrid", key="tox_model")
        
        tox_dir.mkdir(parents=True, exist_ok=True)
        stop_file = tox_dir / "STOP"

        if is_running:
            st.info("ToxinPred 2.0 is running...", icon=":material/hourglass_top:")
            if st.button("Stop ToxinPred", icon=":material/stop_circle:"):
                with open(stop_file, "w") as f: f.write("stop")
                st.warning("Stop signal sent.")
            render_log_viewer(log_file, running=True)
            time.sleep(2); safe_rerun()
        else:
            run_label = "Re-run ToxinPred 2.0" if is_completed else "Run ToxinPred 2.0"
            if st.button(run_label, icon=":material/play_arrow:"):
                # Filter peptides
                filtered_fasta, valid_count, _ = filter_fasta_by_length(input_fasta, tox_dir, min_len=4)
                if valid_count == 0: st.error("No valid peptides found.")
                else:
                    launch_background_worker(status_file, stop_file, pipeline.run_toxinpred, fasta_file=filtered_fasta, threshold=threshold, model=model_type)
                    safe_rerun()

        if is_completed:
            elapsed = status_content.split(":")[1] if ":" in status_content else "N/A"
            st.success("ToxinPred Results Available.")
            st.caption(f"Elapsed time: {elapsed} seconds")
            show_file_info("Result CSV", results_file)
            if results_file.exists():
                try:
                    import csv
                    total, n_safe = 0, 0
                    with open(results_file, 'r') as f:
                        reader = csv.DictReader(f)
                        for row in reader:
                            total += 1
                            if row.get('Prediction') == 'Non-Toxin': n_safe += 1
                    st.info(f"**Result Summary:** Found {n_safe} Non-Toxic peptides (Safe) out of {total}.", icon=":material/insights:")
                    config.update_project_metadata(PROJECT_PATH, "toxinpred",
                        inputs={"input_file": str(input_fasta)}, outputs={"result_file": str(results_file)},
                        parameters={"threshold": threshold, "model": model_type, "elapsed_seconds": elapsed, "safe_count": n_safe}
                    )
                except: pass
        elif status_content == "failed":
            st.error("ToxinPred failed. Check logs.")

    if not is_running:
        render_log_viewer(log_file, running=False,
                          failed=(status_content == "failed"))

    st.divider()
    _, col_proceed = st.columns([3, 2])
    with col_proceed:
        st.button("Proceed to IL2Pred", on_click=set_step, args=("10. IL2Pred",), use_container_width=True, icon=":material/arrow_forward:")

# ---------------------------------------------------------
# STEP 10: IL2Pred
# ---------------------------------------------------------
elif step == "10. IL2Pred":
    st.markdown(ui.step_header("10. IL2Pred", "Predicts which peptides induce IL-2."),
                unsafe_allow_html=True)

    # --- Input Generation ---
    with st.expander("Generate Input Peptides", expanded=True):
        st.markdown("Cytokine prediction will run on peptides that passed the **safety checks** in the previous step (non-allergenic and non-toxic).")
        algpred_res = INTERMEDIATE_DIR / "algpred" / "algpred" / "algpred_results.csv"
        toxinpred_res = INTERMEDIATE_DIR / "toxinpred" / "toxinpred" / "toxinpred_results.csv"
        cytokine_input_fasta = INTERMEDIATE_DIR / "inputs" / "safe_peptides.fasta"
        safe_proteins_fasta = INTERMEDIATE_DIR / "inputs" / "safe_proteins.fasta"
        can_generate = algpred_res.exists() and toxinpred_res.exists()

        if not can_generate:
            st.warning("AlgPred or ToxinPred results not found. Please run them in Step 7 & 8.")

        if st.button("Generate Input FASTA from Safety Results", disabled=not can_generate):
            try:
                try:
                    import csv
                    non_allergens = set()
                    with open(algpred_res, 'r') as f:
                        reader = csv.DictReader(f)
                        alg_id_col = 'Subject' if 'Subject' in reader.fieldnames else 'ID'
                        for row in reader:
                            if row.get('Prediction') == 'Non-Allergen':
                                non_allergens.add(row.get(alg_id_col))
                except Exception as e:
                    st.error(f"Error reading AlgPred results: {e}"); st.stop()
                
                try:
                    non_toxins = set()
                    with open(toxinpred_res, 'r') as f:
                        reader = csv.DictReader(f)
                        tox_id_col = 'ID' if 'ID' in reader.fieldnames else 'Subject'
                        for row in reader:
                            if row.get('Prediction') == 'Non-Toxin':
                                non_toxins.add(row.get(tox_id_col))
                except Exception as e:
                    st.error(f"Error reading ToxinPred results: {e}"); st.stop()

                safe_subjects = non_allergens.intersection(non_toxins)

                if not safe_subjects:
                    st.error("No peptides were predicted as both non-allergenic and non-toxic.")
                else:
                    # Try multiple possible source files in order of priority
                    peptide_sources = [
                        INTERMEDIATE_DIR / "inputs" / "vaxign_peptides.fasta",
                        INTERMEDIATE_DIR / "inputs" / "vaxign_sb_peptides.fasta",
                        INTERMEDIATE_DIR / "inputs" / "SB_peptides.fasta",
                        INTERMEDIATE_DIR / "peptide.fasta",
                    ]
                    seq_map = {}
                    source_file = None
                    for src in peptide_sources:
                        if src.exists():
                            with open(src, 'r') as f:
                                header = None
                                for line in f:
                                    line = line.strip()
                                    if line.startswith('>'): header = line[1:]
                                    elif header: seq_map[header] = line; header = None
                            source_file = src
                            break
                    
                    if not source_file:
                        st.error("No peptide FASTA file found to extract sequences from."); st.stop()
                    
                    safe_pep_seqs = set()
                    with open(cytokine_input_fasta, 'w') as f:
                        count = 0
                        for subject in safe_subjects:
                            if subject in seq_map:
                                f.write(f">{subject}\n{seq_map[subject]}\n")
                                safe_pep_seqs.add(seq_map[subject])
                                count += 1
                        st.success(f"Generated `{cytokine_input_fasta.name}` with {count} safe peptides.")

                    # Generate Safe Proteins (Proteins containing safe peptides)
                    prot_source = INTERMEDIATE_DIR / "inputs" / "SB_proteins.fasta"
                    if not prot_source.exists(): prot_source = INTERMEDIATE_DIR / "master_proteins.fasta"
                    
                    if prot_source.exists() and safe_pep_seqs:
                        prot_count = 0
                        with open(safe_proteins_fasta, 'w') as f_out, open(prot_source, 'r') as f_in:
                            p_header = None
                            p_seq = []
                            
                            def process_protein(h, s):
                                full_s = "".join(s)
                                # Check if protein contains any safe peptide
                                for pep in safe_pep_seqs:
                                    if pep in full_s:
                                        f_out.write(f">{h}\n{full_s}\n")
                                        return 1
                                return 0

                            for line in f_in:
                                line = line.strip()
                                if line.startswith(">"):
                                    if p_header: prot_count += process_protein(p_header, p_seq)
                                    p_header = line[1:]
                                    p_seq = []
                                else: p_seq.append(line)
                            if p_header: prot_count += process_protein(p_header, p_seq)
                        
                        if prot_count > 0:
                            st.success(f"Generated `{safe_proteins_fasta.name}` with {prot_count} proteins containing safe peptides.")
                            show_file_info("Safe Proteins", safe_proteins_fasta)

            except Exception as e:
                st.error(f"Failed to process safety results: {e}")
                traceback.print_exc()

    # --- Cytokine Tool Execution ---
    st.subheader("2. Run Predictions")
    pep_options = [f for f in ["inputs/safe_peptides.fasta", "inputs/vaxign_sb_peptides.fasta", "inputs/vaxign_peptides.fasta", "inputs/SB_peptides.fasta", "inputs/WB_peptides.fasta", "inputs/NB_peptides.fasta", "peptide.fasta"] if (PROJECT_PATH / f).exists() or (INTERMEDIATE_DIR / f).exists()]
    if pep_options:
        selected_input = st.selectbox("Select Input Peptides:", pep_options, key="il2pred_input")
        input_fasta = INTERMEDIATE_DIR / selected_input
    else:
        input_fasta = INTERMEDIATE_DIR / "safe_peptides.fasta"

    il2_dir = INTERMEDIATE_DIR / "il2pred"
    log_file = il2_dir / "il2pred" / "il2pred.log"
    results_file = il2_dir / "il2pred" / "il2pred_results.csv"
    status_file = il2_dir / "status.txt"

    status_content, is_running = worker_status(status_file)
    is_completed = status_content.startswith("completed")

    st.markdown(ui.section_header("File Status", "ui:folder"), unsafe_allow_html=True)
    show_file_info("Input FASTA", input_fasta)
    if (INTERMEDIATE_DIR / "inputs" / "safe_proteins.fasta").exists():
        show_file_info("Safe Proteins", INTERMEDIATE_DIR / "inputs" / "safe_proteins.fasta")
    show_file_info("Log File", log_file)

    if not input_fasta.exists():
        st.info("Please generate the input FASTA file above to run cytokine predictions.")
    else:
        col1, col2, col3 = st.columns(3)
        with col1: threshold = st.slider("Threshold", 0.0, 1.0, 0.6, key="il2_thresh")
        with col2: job_type = st.selectbox("Job Type", [1, 2, 3], format_func=lambda x: {1: "IL-2 vs non-IL-2", 2: "IL-2 vs other cytokine", 3: "IL-2 vs random"}[x], key="il2_job")
        with col3: model_type = st.selectbox("Model", [1, 2], format_func=lambda x: "ET" if x == 1 else "Hybrid", key="il2_model")
        
        il2_dir.mkdir(parents=True, exist_ok=True)
        stop_file = il2_dir / "STOP"

        if is_running:
            st.info("IL2Pred is running...", icon=":material/hourglass_top:")
            if st.button("Stop IL2Pred", icon=":material/stop_circle:"):
                with open(stop_file, "w") as f: f.write("stop")
                st.warning("Stop signal sent.")
            render_log_viewer(log_file, running=True)
            time.sleep(2); safe_rerun()
        else:
            run_label = "Re-run IL2Pred" if is_completed else "Run IL2Pred"
            if st.button(run_label, icon=":material/play_arrow:"):
                filtered_fasta, valid_count, _ = filter_fasta_by_length(input_fasta, il2_dir)
                if valid_count == 0: st.error(f"No valid sequences found.")
                else:
                    launch_background_worker(status_file, stop_file, pipeline.run_il2pred, fasta_file=filtered_fasta, threshold=threshold, model=model_type, job=job_type)
                    safe_rerun()

        if is_completed:
            elapsed = status_content.split(":")[1] if ":" in status_content else "N/A"
            st.success("IL2Pred Results Available.")
            st.caption(f"Elapsed time: {elapsed} seconds")
            show_file_info("Result CSV", results_file)
            if results_file.exists():
                try:
                    import csv
                    total, n_ind = 0, 0
                    with open(results_file, 'r') as f:
                        reader = csv.DictReader(f)
                        for row in reader:
                            total += 1
                            if row.get('Prediction') == 'il2 inducing': n_ind += 1
                    st.info(f"**Result Summary:** Found {n_ind} IL-2 Inducers out of {total}.", icon=":material/insights:")
                    config.update_project_metadata(PROJECT_PATH, "il2pred",
                        inputs={"input_file": str(input_fasta)}, outputs={"result_file": str(results_file)},
                        parameters={"threshold": threshold, "model": model_type, "job": job_type, "elapsed_seconds": elapsed, "inducer_count": n_ind}
                    )
                except: pass
        elif status_content == "failed":
            st.error("IL2Pred failed. Check logs.")

    if not is_running:
        render_log_viewer(log_file, running=False,
                          failed=(status_content == "failed"))

    st.divider()
    _, col_proceed = st.columns([3, 2])
    with col_proceed:
        st.button("Proceed to IL4Pred", on_click=set_step, args=("11. IL4Pred",), use_container_width=True, icon=":material/arrow_forward:")

# ---------------------------------------------------------
# STEP 11: IL4Pred
# ---------------------------------------------------------
elif step == "11. IL4Pred":
    st.markdown(ui.step_header("11. IL4Pred", "Predicts which peptides induce IL-4, in a human or mouse host."),
                unsafe_allow_html=True)

    st.subheader("Run Predictions")
    pep_options = [f for f in ["inputs/safe_peptides.fasta", "inputs/vaxign_sb_peptides.fasta", "inputs/vaxign_peptides.fasta", "inputs/SB_peptides.fasta", "inputs/WB_peptides.fasta", "inputs/NB_peptides.fasta", "peptide.fasta"] if (PROJECT_PATH / f).exists() or (INTERMEDIATE_DIR / f).exists()]
    if pep_options:
        selected_input = st.selectbox("Select Input Peptides:", pep_options, key="il4pred_input")
        input_fasta = INTERMEDIATE_DIR / selected_input
    else:
        input_fasta = INTERMEDIATE_DIR / "safe_peptides.fasta"

    il4_dir = INTERMEDIATE_DIR / "il4pred"
    log_file = il4_dir / "il4pred" / "il4pred.log"
    results_file = il4_dir / "il4pred" / "il4pred_results.csv"
    status_file = il4_dir / "status.txt"

    status_content, is_running = worker_status(status_file)
    is_completed = status_content.startswith("completed")

    st.markdown(ui.section_header("File Status", "ui:folder"), unsafe_allow_html=True)
    show_file_info("Input FASTA", input_fasta)
    show_file_info("Log File", log_file)

    # Unlike the other predictors, IL4Pred rejects the entire input file if a
    # single peptide falls outside 9-22 aa, so the run below filters first.
    # Say so before the run rather than letting the count change silently.
    st.caption(
        f"IL4Pred only accepts peptides of {config.IL4PRED_MIN_LEN}-{config.IL4PRED_MAX_LEN} "
        "amino acids. Anything outside that range is dropped from the input before the run, "
        "and the counts below report how many were kept."
    )

    if not input_fasta.exists():
        st.info("Please generate the input FASTA file above to run cytokine predictions.")
    else:
        col1, col2, col3 = st.columns(3)
        with col1: il4_thresh = st.slider("Threshold", 0.0, 1.0, 0.5, key="il4_thresh")
        with col2: il4_host = st.selectbox("Host", [1, 2], format_func=lambda x: "Human" if x == 1 else "Mouse", key="il4_host")
        with col3: il4_job = st.selectbox("Model", [1, 2, 3], format_func=lambda x: {1: "Main", 2: "Alternate 1", 3: "Alternate 2"}[x], key="il4_job")

        il4_dir.mkdir(parents=True, exist_ok=True)
        stop_file = il4_dir / "STOP"

        if is_running:
            st.info("IL4Pred is running...", icon=":material/hourglass_top:")
            if st.button("Stop IL4Pred", icon=":material/stop_circle:"):
                with open(stop_file, "w") as f: f.write("stop")
                st.warning("Stop signal sent.")
            render_log_viewer(log_file, running=True)
            time.sleep(2); safe_rerun()
        else:
            run_label = "Re-run IL4Pred" if is_completed else "Run IL4Pred"
            if st.button(run_label, icon=":material/play_arrow:"):
                filtered_fasta, valid_count, total_count = filter_fasta_by_length(
                    input_fasta, il4_dir,
                    min_len=config.IL4PRED_MIN_LEN, max_len=config.IL4PRED_MAX_LEN
                )
                if valid_count == 0:
                    st.error(
                        f"None of the {total_count} sequences in `{input_fasta.name}` are "
                        f"{config.IL4PRED_MIN_LEN}-{config.IL4PRED_MAX_LEN} aa, so there is nothing "
                        "for IL4Pred to score. Pick a peptide FASTA rather than whole proteins."
                    )
                else:
                    dropped = total_count - valid_count
                    if dropped:
                        st.warning(f"Skipped {dropped} of {total_count} sequences outside {config.IL4PRED_MIN_LEN}-{config.IL4PRED_MAX_LEN} aa; running on the remaining {valid_count}.")
                    launch_background_worker(status_file, stop_file, pipeline.run_il4pred, fasta_file=filtered_fasta, threshold=il4_thresh, host=il4_host, job=il4_job)
                    safe_rerun()

        if is_completed:
            elapsed = status_content.split(":")[1] if ":" in status_content else "N/A"
            st.success("IL4Pred Results Available.")
            st.caption(f"Elapsed time: {elapsed} seconds")
            show_file_info("Result CSV", results_file)
            if results_file.exists():
                try:
                    import csv
                    total, n_ind = 0, 0
                    with open(results_file, 'r') as f:
                        reader = csv.DictReader(f)
                        for row in reader:
                            total += 1
                            # il4pred2.py writes "IL4-inducing" / "IL4 non-inducing".
                            if row.get('Prediction') == 'IL4-inducing': n_ind += 1
                    st.info(f"**Result Summary:** Found {n_ind} IL-4 Inducers out of {total}.", icon=":material/insights:")
                    config.update_project_metadata(PROJECT_PATH, "il4pred",
                        inputs={"input_file": str(input_fasta)}, outputs={"result_file": str(results_file)},
                        parameters={"threshold": il4_thresh, "host": il4_host, "job": il4_job, "elapsed_seconds": elapsed, "inducer_count": n_ind}
                    )
                except Exception:
                    pass
            ui_logic.render_il4pred_results(results_file)
        elif status_content == "failed":
            st.error("IL4Pred failed. Check logs.")
            if log_file.exists():
                with st.expander("Logs", expanded=True):
                    with open(log_file, "r") as f: st.code("".join(f.readlines()[-50:]))

    if not is_running:
        render_log_viewer(log_file, running=False,
                          failed=(status_content == "failed"))

    st.divider()
    _, col_proceed = st.columns([3, 2])
    with col_proceed:
        st.button("Proceed to IFNEpitope", on_click=set_step, args=("12. IFNEpitope",), use_container_width=True, icon=":material/arrow_forward:")

# ---------------------------------------------------------
# STEP 12: IFNEpitope
# ---------------------------------------------------------
elif step == "12. IFNEpitope":
    st.markdown(ui.step_header("12. IFNEpitope", "Predicts which epitopes induce interferon gamma."),
                unsafe_allow_html=True)
    
    pep_options = [f for f in ["inputs/safe_peptides.fasta", "inputs/vaxign_sb_peptides.fasta", "inputs/vaxign_peptides.fasta", "inputs/SB_peptides.fasta", "inputs/WB_peptides.fasta", "inputs/NB_peptides.fasta", "peptide.fasta"] if (PROJECT_PATH / f).exists() or (INTERMEDIATE_DIR / f).exists()]
    if pep_options:
        selected_input = st.selectbox("Select Input Peptides:", pep_options, key="ifn_input")
        input_fasta = INTERMEDIATE_DIR / selected_input
    else:
        input_fasta = INTERMEDIATE_DIR / "safe_peptides.fasta"

    ifn_dir = INTERMEDIATE_DIR / "ifnepitope"
    log_file = ifn_dir / "ifnepitope" / "ifnepitope.log"
    results_file = ifn_dir / "ifnepitope" / "ifnepitope_results.csv"
    status_file = ifn_dir / "status.txt"
    
    status_content, is_running = worker_status(status_file)
    is_completed = status_content.startswith("completed")

    st.markdown(ui.section_header("File Status", "ui:folder"), unsafe_allow_html=True)
    show_file_info("Input FASTA", input_fasta)
    show_file_info("Log File", log_file)

    if not input_fasta.exists():
        st.warning("Input FASTA not found. Please run an earlier step to generate it.")
    else:
        col1, col2, col3 = st.columns(3)
        with col1: ifn_job = st.selectbox("Job Type", [1, 3], format_func=lambda x: "1: Predict" if x == 1 else "3: Scan", key="ifn_job")
        with col2: ifn_host = st.selectbox("Host", [1, 2], format_func=lambda x: "Human" if x == 1 else "Mouse", key="ifn_host")
        with col3: ifn_thresh = st.slider("Threshold", 0.0, 1.0, 0.50, key="ifn_thresh")
        ifn_window = 8
        if ifn_job == 3: ifn_window = st.slider("Window Length (Scan Mode)", 8, 20, 8, key="ifn_win")
        
        ifn_dir.mkdir(parents=True, exist_ok=True)
        stop_file = ifn_dir / "STOP"

        if is_running:
            st.info("IFNEpitope is running...", icon=":material/hourglass_top:")
            if st.button("Stop IFNEpitope", icon=":material/stop_circle:"):
                with open(stop_file, "w") as f: f.write("stop")
                st.warning("Stop signal sent.")
            render_log_viewer(log_file, running=True)
            time.sleep(2); safe_rerun()
        else:
            run_label = "Re-run IFNEpitope" if is_completed else "Run IFNEpitope"
            if st.button(run_label, icon=":material/play_arrow:"):
                filtered_fasta, valid_count, _ = filter_fasta_by_length(input_fasta, ifn_dir, min_len=ifn_window)
                if valid_count == 0:
                    st.error(f"No valid peptides found (Must be >= {ifn_window} AA).")
                else:
                    launch_background_worker(status_file, stop_file, pipeline.run_ifnepitope, fasta_file=filtered_fasta, threshold=ifn_thresh, host=ifn_host, job=ifn_job, window=ifn_window)
                    safe_rerun()

        if is_completed:
            elapsed = status_content.split(":")[1] if ":" in status_content else "N/A"
            st.success("IFNEpitope Results Available.")
            st.caption(f"Elapsed time: {elapsed} seconds")
            show_file_info("Result CSV", results_file)
            
            if results_file.exists():
                try:
                    import csv
                    total, ind = 0, 0
                    with open(results_file, 'r') as f:
                        reader = csv.DictReader(f)
                        for r in reader:
                            total += 1
                            if r.get('Prediction') == 'IFN-γ inducer': ind += 1
                    st.info(f"**Result Summary:** Found {ind} IFN-γ Inducers out of {total}.", icon=":material/insights:")
                    config.update_project_metadata(PROJECT_PATH, "ifnepitope",
                        inputs={"input_file": str(input_fasta)}, outputs={"result_file": str(results_file)},
                        parameters={"threshold": ifn_thresh, "host": ifn_host, "job": ifn_job, "window": ifn_window, "elapsed_seconds": elapsed, "inducer_count": ind}
                    )
                except: pass
        elif status_content == "failed":
            st.error("IFNEpitope failed. Check logs.")

    if not is_running:
        render_log_viewer(log_file, running=False,
                          failed=(status_content == "failed"))

    st.divider()
    _, col_proceed = st.columns([3, 2])
    with col_proceed:
        st.button("Proceed to Results", on_click=set_step, args=("13. Results",), use_container_width=True, icon=":material/arrow_forward:")

# ---------------------------------------------------------
# STEP 13: Results Dashboard
# ---------------------------------------------------------
# elif step == "13. Dashboard":
#     st.warning("Dashboard is currently disabled.")
#     # dashboard.render_dashboard()
#     
#     st.divider()
#     _, col_proceed = st.columns([3, 2])
#     with col_proceed:
#         st.button("Proceed to Publication Figures", on_click=set_step, args=("14. Publication Figures",), use_container_width=True)

# ---------------------------------------------------------
# STEP 13: Results
# ---------------------------------------------------------
elif step == "13. Results":
    st.markdown(ui.step_header("13. Results", "Every tool's main results file, collected under one consistent naming scheme."),
                unsafe_allow_html=True)
    st.markdown(
        "One main results file per tool. Each step writes its output under its "
        "own conventions and no two agree \u2014 DeepLoc writes `results.csv`, "
        "DeepTMHMM `result.json`, Vaxign-ML `<input>.result.tsv`, the Raghava "
        "tools nest one directory deeper than their own name, GibbsCluster "
        "writes one `.ds.out` per group count. This page resolves all of them."
    )

    collected_dir = PROJECT_PATH / "results"
    summary_df = tool_results.summary(PROJECT_PATH)
    n_found = int(summary_df["Found"].sum())
    errors = summary_df[summary_df["Error"] != ""]

    # Rows and Size_KB hold None for tools that have not run, which makes them
    # object columns; .fillna(0) on those warns about downcasting under pandas
    # 2 and is slated to change behaviour, so coerce to numeric first.
    n_rows = pd.to_numeric(summary_df["Rows"], errors="coerce").fillna(0)
    n_kb = pd.to_numeric(summary_df["Size_KB"], errors="coerce").fillna(0)

    c1, c2, c3 = st.columns(3)
    c1.metric("Tools with results", f"{n_found} / {len(summary_df)}")
    c2.metric("Total rows", f"{int(n_rows.sum()):,}")
    c3.metric("On disk", f"{n_kb.sum()/1024:.1f} MB")

    show = summary_df.copy()
    show["Found"] = show["Found"].map({True: "\u2705", False: "\u2014"})
    show["Rows"] = show["Rows"].map(lambda v: "" if pd.isna(v) else f"{int(v):,}")
    show["Size_KB"] = show["Size_KB"].map(lambda v: "" if pd.isna(v) else f"{v:,.1f}")
    st.dataframe(show[["Step", "Tool", "Found", "Rows", "Size_KB", "Source", "Note"]],
                 use_container_width=True, hide_index=True)

    if not errors.empty:
        st.warning("Some results could not be parsed:")
        for _, r in errors.iterrows():
            st.caption(f"\u2022 **{r['Tool']}** (`{r['Source']}`): {r['Error']}")

    if n_found == 0:
        st.info("No tool results in this project yet. Run some steps first.")
    else:
        st.divider()
        st.subheader("Collect")
        st.caption(
            "Writes a tidy copy into `results/` with consistent, step-numbered "
            "names, and a single workbook with one sheet per tool. Each tool's "
            "own output stays exactly where it is \u2014 this is a copy, not a move."
        )

        if st.button("\U0001F4E6 Collect results", use_container_width=True,
                     key="collect_results"):
            with st.spinner("Collecting\u2026"):
                try:
                    written = tool_results.write_canonical(PROJECT_PATH, collected_dir)
                    wb = collected_dir / "veda_all_results.xlsx"
                    sheets, skipped = tool_results.write_workbook(PROJECT_PATH, wb)
                    st.session_state["results_collected"] = {
                        "files": [(t.label, str(path), rows) for t, path, rows in written],
                        "workbook": str(wb),
                        "sheets": len(sheets),
                        "skipped": skipped,
                    }
                except Exception as exc:
                    st.error(f"Collection failed: {type(exc).__name__}: {exc}")

        collected = st.session_state.get("results_collected")
        if collected:
            st.success(
                f"\u2705 Wrote {len(collected['files'])} result files and a "
                f"{collected['sheets']}-sheet workbook into `results/`"
            )
            for label, msg in collected.get("skipped", []):
                st.caption(f"\u2022 skipped **{label}**: {msg}")

            wb_path = Path(collected["workbook"])
            if wb_path.exists():
                with open(wb_path, "rb") as f:
                    st.download_button(
                        "\U0001F4D7 Download all results (one .xlsx, one sheet per tool)",
                        f, file_name=wb_path.name, use_container_width=True,
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )

            zip_path = collected_dir / "veda_results.zip"
            try:
                with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                    for _label, path_str, _rows in collected["files"]:
                        zf.write(path_str, Path(path_str).name)
                with open(zip_path, "rb") as f:
                    st.download_button("\U0001F5C2\uFE0F Download all results (zip of CSVs)",
                                       f, file_name=zip_path.name, mime="application/zip",
                                       use_container_width=True)
            except Exception as exc:
                st.caption(f"Could not build the zip: {type(exc).__name__}: {exc}")

        st.divider()
        st.subheader("Individual files")
        for _, row in summary_df[summary_df["Found"]].iterrows():
            tool = tool_results.BY_KEY[row["Key"]]
            dest = collected_dir / tool.canonical
            cols = st.columns([3, 1.4, 1.6])
            cols[0].markdown(f"**{row['Step']}. {row['Tool']}**  \n`{row['Source']}`")
            cols[1].caption("" if pd.isna(row["Rows"]) else f"{int(row['Rows']):,} rows")
            if dest.exists():
                with open(dest, "rb") as f:
                    cols[2].download_button("\u2b07 CSV", f, file_name=tool.canonical,
                                            mime="text/csv", use_container_width=True,
                                            key=f"dl_result_{tool.key}")
            else:
                cols[2].caption("Collect first")

    st.divider()
    _, col_proceed = st.columns([3, 2])
    with col_proceed:
        st.button("\u27a1\ufe0f Proceed to Publication Figures", on_click=set_step,
                  args=("14. Publication Figures",), use_container_width=True)

# ---------------------------------------------------------
# STEP 14: Publication Figures
# ---------------------------------------------------------
elif step == "14. Publication Figures":
    st.markdown(ui.step_header("14. Publication Figures", "Ten figures over the whole pipeline, each sized and downloadable on its own."),
                unsafe_allow_html=True)
    dashboard.render_publication_figures()


# The address bar is written last, once the page has been decided, so a
# browser refresh comes back to this project and this step instead of the
# chooser. The home block does its own call before st.stop().
_sync_url()
