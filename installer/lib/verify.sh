#!/usr/bin/env bash
# VEDA installer :: stage 9 -- prove the install actually works.
#
# A green install that cannot run a prediction is worthless, so this stage
# executes every tool against a tiny real input and checks the output. It is
# also the body of ./veda-doctor, which can be re-run at any time.
#
# Each check reports PASS / FAIL / SKIP:
#   SKIP  the tool is not installed (licence-gated, or Docker absent).
#         Not an error -- the matching pipeline step is simply unavailable.
#   FAIL  the tool is installed but does not run. This is a real problem.
#
# Exit status: non-zero only when a CORE check fails, or when any installed
# tool fails. Missing optional tools never fail the doctor.

VEDA_CHK_PASS=0
VEDA_CHK_FAIL=0
VEDA_CHK_SKIP=0
declare -ga VEDA_CHK_REPORT=()

veda::verify() {
    stage_header "Verification"

    VEDA_VERIFY_WORK="$VEDA_HOME/tmp/verify-$$"
    mkdir -p "$VEDA_VERIFY_WORK"
    trap 'veda::_verify_cleanup' RETURN

    veda::_mk_fixtures

    # --- core: nothing works without these -------------------------------
    veda::_chk core "micromamba"        veda::_t_mamba
    veda::_chk core "veda-ui python"    veda::_t_py veda-ui
    veda::_chk core "veda-tools python" veda::_t_py veda-tools
    veda::_chk core "veda-tmhmm python" veda::_t_py veda-tmhmm
    veda::_chk core "veda-ifn python"   veda::_t_py veda-ifn
    veda::_chk core "veda-il2 python"   veda::_t_py veda-il2
    veda::_chk core "config.py loads"   veda::_t_config
    veda::_chk core "streamlit"         veda::_t_streamlit
    veda::_chk core "veda_paths.json"   veda::_t_paths_json
    veda::_chk core "env isolation"     veda::_t_isolation
    veda::_chk core "BLAST (blastp)"    veda::_t_blastp
    veda::_chk core "tcsh interpreter"  veda::_t_tcsh
    veda::_chk core "perl interpreter"  veda::_t_perl

    # --- prediction tools -------------------------------------------------
    veda::_chk tool "NetMHCpan 4.2"     veda::_t_netmhcpan
    veda::_chk tool "NetMHCIIpan 4.3"   veda::_t_netmhciipan
    veda::_chk tool "GibbsCluster 2.0"  veda::_t_gibbs
    veda::_chk tool "Seq2Logo 2.2"      veda::_t_seq2logo
    veda::_chk tool "AlgPred 2.0"       veda::_t_algpred
    veda::_chk tool "ToxinPred 2.0"     veda::_t_toxinpred
    veda::_chk tool "IL2Pred"           veda::_t_il2pred
    veda::_chk tool "IL4Pred 2.0"       veda::_t_il4pred
    veda::_chk tool "IFNEpitope 2.0"    veda::_t_ifnepitope
    veda::_chk tool "DeepLoc 2.1"       veda::_t_deeploc
    veda::_chk tool "DeepTMHMM (biolib)" veda::_t_biolib
    veda::_chk tool "Vaxign-ML wrapper" veda::_t_vaxign_wrapper
    veda::_chk tool "Vaxign-ML image"   veda::_t_vaxign_image
    veda::_chk tool "DeepTMHMM image"   veda::_t_tmhmm_image
    veda::_chk tool "launcher"          veda::_t_launcher

    veda::_verify_report
}

# --- harness ----------------------------------------------------------------

# _chk <class> <label> <fn...>   class is "core" or "tool"
veda::_chk() {
    local class=$1 label=$2; shift 2
    local out rc
    # The `&& ... || ...` form is load-bearing: a bare `out=$(...)` would be a
    # failing simple command under `set -e`, firing the ERR trap and aborting
    # the whole run on the first failed or skipped check. Wrapping it in an
    # || list also suppresses `set -e` inside the called check function, so
    # the individual tests can use plain pipelines without guarding each one.
    out=$("$@" 2>&1) && rc=0 || rc=$?

    case $rc in
        0)
            VEDA_CHK_PASS=$(( VEDA_CHK_PASS + 1 ))
            printf '   %s✔%s %-22s %s%s%s\n' "$C_GREEN" "$C_RESET" "$label" "$C_DIM" "${out:-ok}" "$C_RESET"
            VEDA_CHK_REPORT+=("PASS|$class|$label|$out")
            veda::_log_raw "CHECK PASS $label :: $out"
            ;;
        77)
            VEDA_CHK_SKIP=$(( VEDA_CHK_SKIP + 1 ))
            printf '   %s○%s %-22s %s%s%s\n' "$C_YELLOW" "$C_RESET" "$label" "$C_DIM" "${out:-not installed}" "$C_RESET"
            VEDA_CHK_REPORT+=("SKIP|$class|$label|$out")
            veda::_log_raw "CHECK SKIP $label :: $out"
            ;;
        *)
            VEDA_CHK_FAIL=$(( VEDA_CHK_FAIL + 1 ))
            printf '   %s✘%s %-22s %s\n' "$C_RED" "$C_RESET" "$label" "${out:-failed}"
            VEDA_CHK_REPORT+=("FAIL|$class|$label|$out")
            veda::_log_raw "CHECK FAIL $label :: $out"
            ;;
    esac
    return 0
}

skip() { printf '%s' "$1"; return 77; }

# The last line of a tool log that is worth repeating: not blank, not a
# comment, not one of the banner rules these tools like to print. A check
# reports this when it has nothing better, so a failure says something.
veda::_last_line() {
    local line
    line=$(grep -viE '^[[:space:]]*$|^[[:space:]]*#|^[=-]{5,}$' "$1" 2>/dev/null | tail -1)
    # GibbsCluster writes a log in which EVERY line is a #-comment, so the
    # filter above leaves nothing and the caller reported "clustered nothing:"
    # with no reason after the colon at all. A commented reason beats a blank
    # one: fall back to the last non-blank line, whatever it looks like.
    [[ -n "$line" ]] || line=$(grep -vE '^[[:space:]]*$' "$1" 2>/dev/null | tail -1)
    printf '%s' "${line:0:160}"
}

# --- fixtures ---------------------------------------------------------------

# Keep the work directory when a check failed.
#
# Each check reports only the LAST line of its tool's log (see _t_raghava).
# For a Python traceback that is the exception message alone -- the frames
# naming the failing line are above it, and are exactly what a diagnosis
# needs. Deleting the directory unconditionally destroyed the only copy of
# the evidence for the failure it had just reported, which is how
# "TypeError: cannot concatenate object of type '<class 'list'>'" reached two
# separate bug reports with no way to tell which line raised it.
#
# On a clean run nothing is kept. Previously-kept directories are pruned
# after a week so this cannot grow without bound.
veda::_verify_cleanup() {
    local w=${VEDA_VERIFY_WORK:-}
    [[ -n "$w" && -d "$w" ]] || return 0

    if (( ${VEDA_CHK_FAIL:-0} > 0 )); then
        log_warn "the failing checks' tool logs have been kept in:"
        log_warn "  $w"
        log_warn "  send *.log from there when reporting a tool failure"
        # Prune anything kept by an earlier run more than a week ago.
        find "$VEDA_HOME/tmp" -maxdepth 1 -type d -name 'verify-*' \
            ! -path "$w" -mtime +7 -exec rm -rf {} + 2>/dev/null || true
        return 0
    fi

    rm -rf "$w"
}

veda::_mk_fixtures() {
    local w=$VEDA_VERIFY_WORK
    # Every fixture is real sequence, short enough that each check costs about
    # a second. Which check eats which:
    #
    #   pep9.txt   NetMHCpan            three 9-mers, one per line
    #   pep.fa     the five Raghava-lab tools (never one sequence: they build a
    #              1-D feature array from a single peptide and sklearn then
    #              rejects it with "Expected 2D array, got 1D array instead")
    #   pep15.fa   NetMHCIIpan          15-mers, MHC-II's binding core plus flanks
    #   pep20.txt  GibbsCluster         a population, not a handful: clustering
    #              three peptides is not a test of anything
    #   msa9.fa    Seq2Logo             the same nonamers as an aligned FASTA.
    #              Seq2Logo takes an alignment, so every sequence must be the
    #              same length -- mixing in an 8-mer makes it exit non-zero
    #              having written nothing.
    #   prot.fa    DeepLoc / DeepTMHMM, if either is ever run for real
    #
    # 9-mers: valid input for MHC-I, AlgPred, ToxinPred, IL2Pred.
    printf 'AAAWYLWEV\nSLYNTVATL\nGILGFVFTL\n' >"$w/pep9.txt"
    # Short FASTA for the peptide-level predictors.
    printf '>pep1\nAAAWYLWEV\n>pep2\nSLYNTVATL\n>pep3\nGILGFVFTL\n' >"$w/pep.fa"
    # 15-mers for MHC-II.
    printf '>mhc2_1\nPKYVKQNTLKLATGM\n>mhc2_2\nAGFKGEQGPKGEPGP\n' >"$w/pep15.fa"
    # 20 nonamers, all exactly 9 residues -- well-known HLA-A*02:01 ligands.
    printf '%s\n' AAAWYLWEV SLYNTVATL GILGFVFTL NLVPMVATV YLLEMLWRL \
                  ILKEPVHGV LLFGYPVYV RMFPNAPYL VLQAGFFLL ALWGFFPVL \
                  YMLDLQPET TLGIVCPIC KVAELVHFL MLDLQPETT FLPSDFFPS \
                  GLCTLVAML CLGGLLTMV SLLMWITQC KLVALGINA ITDQVPFSV \
        >"$w/pep20.txt"
    # The same peptides as an alignment, generated from the list so the two
    # cannot drift apart.
    awk '{ print ">p" NR "\n" $0 }' "$w/pep20.txt" >"$w/msa9.fa"
    # A short protein for DeepLoc / DeepTMHMM.
    printf '>sp_test\nMKTIIALSYIFCLVFAQKLPGNDNSTATLCLGHHAVPNGTLVKTITDDQIEVTNATELVQ\n' >"$w/prot.fa"

    # Runner for the Raghava-lab scripts -- see veda::_t_raghava.
    #
    # It restores DataFrame.append, which pandas removed in 2.0 and which
    # several of these scripts still call. The workers write an equivalent
    # shim into the tool's own directory at run time; this is the same patch,
    # kept out of the tool tree so the check does not depend on a worker
    # having been run first, and so -I can keep the tool directory off
    # sys.path.
    cat >"$w/shim.py" <<'PYSHIM'
import sys
import pandas as pd

# Monkey-patch DataFrame.append, which pandas removed in 2.0.
#
# This has to reproduce pandas 1.5 semantics, not merely forward to concat():
# when `other` was a list that did not hold DataFrames, pandas wrapped it in
# DataFrame(other) first. Leaving that step out makes every
#     df.append(other_df.values.tolist())
# raise the TypeError "cannot concatenate object of type list; only Series and
# DataFrame objs are valid", which reads like a bug in the tool and is really a
# gap in this shim. IFNepitope2 began calling append that way upstream, and the
# failure reached two separate bug reports before it was traced back to here.
if not hasattr(pd.DataFrame, "append"):
    def append(self, other, ignore_index=False, verify_integrity=False, sort=False):
        from pandas import DataFrame, Index, Series, concat
        if isinstance(other, dict):
            if not ignore_index:
                raise TypeError("Can only append a dict if ignore_index=True")
            other = Series(other)
        if isinstance(other, Series):
            if other.name is None and not ignore_index:
                raise TypeError("Can only append a Series if ignore_index=True"
                                " or if the Series has a name")
            index = Index([other.name], name=self.index.name)
            other = other.to_frame().T.infer_objects().rename_axis(index.names)
        elif isinstance(other, (list, tuple)):
            if len(other) and not isinstance(other[0], DataFrame):
                other = DataFrame(other)
                if self.index.name is not None and not ignore_index:
                    other.index.name = self.index.name
        parts = [self, *other] if isinstance(other, (list, tuple)) else [self, other]
        return concat(parts, ignore_index=ignore_index,
                      verify_integrity=verify_integrity, sort=sort)
    pd.DataFrame.append = append

script = sys.argv.pop(1)
sys.argv[0] = script
with open(script, encoding="utf-8-sig") as fh:          # utf-8-sig: some ship a BOM
    source = fh.read()
exec(compile(source, script, "exec"), {"__file__": script, "__name__": "__main__"})
PYSHIM
    log_debug "fixtures in $w"
}

# --- core checks ------------------------------------------------------------

veda::_t_mamba() {
    [[ -x "$VEDA_MAMBA_BIN" ]] || { echo "micromamba missing at $VEDA_MAMBA_BIN"; return 1; }
    "$VEDA_MAMBA_BIN" --version 2>/dev/null | head -1
}

veda::_t_py() {
    local name=$1 py; py=$(env_python "$name")
    [[ -x "$py" ]] || { echo "no interpreter at $py"; return 1; }
    "$py" -V 2>&1 | head -1
}

veda::_t_config() {
    local py; py=$(env_python veda-ui)
    [[ -x "$py" ]] || { echo "veda-ui missing"; return 1; }
    # -I so the tools' stray json.py / typing.py cannot shadow stdlib imports.
    # No f-strings in any Python embedded in this installer.
    #
    # Nesting the same quote character inside an f-string -- f"{x.split("/")}"
    # -- is only legal from Python 3.12 (PEP 701). These snippets run under the
    # environments' own interpreters, which are 3.9 and 3.10, so such an
    # f-string is a SyntaxError there. %-formatting works on every version and
    # cannot produce this class of failure, which is doubly worth avoiding
    # because the error surfaces as "config.py loads: SyntaxError" and points
    # at the wrong file.
    ( cd "$VEDA_APP_DIR/src" && "$py" -I -c '
import sys
sys.path.insert(0, ".")
import config
n = len(getattr(config, "NETMHCPAN_ALLELES", []))
tp = config.TOOL_PYTHON
label = tp.split("/")[-3] if "/" in tp else tp
print("ok, %d MHC-I alleles, TOOL_PYTHON=%s" % (n, label))
' 2>&1 | tail -1 )
}

veda::_t_streamlit() {
    local b; b=$(env_bin veda-ui streamlit)
    [[ -x "$b" ]] || { echo "streamlit not in veda-ui/bin"; return 1; }
    "$b" version 2>/dev/null | head -1 || { echo "streamlit will not run"; return 1; }
}

veda::_t_paths_json() {
    # Same search order as src/config.py: an explicit VEDA_PATHS, then the
    # checkout, then $VEDA_HOME. Checking only the checkout reported the file
    # missing whenever the app was run from a second clone, even though the
    # app itself had just loaded it from $VEDA_HOME.
    local f=""
    local c
    for c in "${VEDA_PATHS:-}" "$VEDA_APP_DIR/veda_paths.json" \
             "${VEDA_HOME:-$HOME/.veda}/veda_paths.json"; do
        [[ -n "$c" && -f "$c" ]] && { f="$c"; break; }
    done
    [[ -n "$f" ]] || { echo "missing; run ./install.sh --only configure"; return 1; }
    local py; py=$(env_python veda-ui)
    "$py" -I -c "
import json,sys
d=json.load(open('$f'))
miss=[k for k,v in d['python'].items() if not v]
print('schema %s, %d interpreters' % (d['schema'], len(d['python'])) if not miss else 'incomplete: %s' % miss)
sys.exit(1 if miss else 0)
" 2>&1
}

# A conda env still reads ~/.local/lib/pythonX.Y/site-packages, and it sits
# BEFORE the env's own site-packages on sys.path. Anything pip-installed with
# --user therefore overrides every version VEDA pins, which is exactly the
# kind of fault that shows up as an inexplicable result rather than an error.
# The launcher sets PYTHONNOUSERSITE=1; this check proves the env would still
# be correct without it, and names what leaks if not.
# Does the isolation WORK -- not "could ~/.local shadow the env".
#
# The first version of this check probed with PYTHONNOUSERSITE unset and failed
# whenever ~/.local held any of these packages. That is a false alarm: ~/.local
# having packages is the normal state on a researcher's machine, and it is not
# a defect as long as VEDA suppresses them. It reported a failure on a
# correctly isolated install, which trains people to ignore the check.
#
# What actually matters, and what this tests:
#   1. with the guard the launcher sets, nothing resolves out of ~/.local, and
#   2. the launcher really does set it.
# The "would shadow" list is kept, but as context on a PASS.
veda::_t_isolation() {
    local py; py=$(env_python veda-ui)
    [[ -x "$py" ]] || { echo "veda-ui missing"; return 1; }

    local probe='
import sys
leaks = []
for m in ("numpy", "pandas", "sklearn", "scipy", "streamlit", "torch"):
    try:
        mod = __import__(m)
    except Exception:
        continue
    f = getattr(mod, "__file__", "") or ""
    if "/.local/" in f:
        leaks.append(m)
print(",".join(leaks))
'
    local guarded unguarded
    guarded=$(PYTHONNOUSERSITE=1 "$py" -c "$probe" 2>/dev/null) || {
        echo "could not probe sys.path"; return 1; }
    unguarded=$(PYTHONNOUSERSITE= "$py" -c "$probe" 2>/dev/null) || unguarded=''

    # Real failure: the guard is set and ~/.local still wins.
    if [[ -n "$guarded" ]]; then
        echo "BROKEN: ~/.local wins even with PYTHONNOUSERSITE=1: $guarded"
        return 1
    fi

    # Real failure: the launcher forgot the guard.
    local cmd=${VEDA_CMD:-veda} launcher
    launcher="$VEDA_HOME/bin/$cmd"
    if [[ -f "$launcher" ]] && ! grep -q 'PYTHONNOUSERSITE=1' "$launcher"; then
        echo "launcher does not set PYTHONNOUSERSITE=1"
        return 1
    fi

    if [[ -n "$unguarded" ]]; then
        echo "env wins; ~/.local would otherwise shadow ${unguarded} (suppressed by the launcher)"
    else
        echo "env takes precedence over ~/.local"
    fi
}

veda::_t_blastp() {
    local b; b=$(env_bin veda-tools blastp)
    [[ -x "$b" ]] || { echo "blastp not in veda-tools/bin (workers look for it there)"; return 1; }
    "$b" -version 2>/dev/null | head -1
}

veda::_t_tcsh() {
    have tcsh || { echo "tcsh missing; NetMHCpan/NetMHCIIpan/GibbsCluster cannot run"; return 1; }
    echo "$(command -v tcsh)"
}

veda::_t_perl() {
    have perl || { echo "perl missing; MERCI motif search cannot run"; return 1; }
    perl -e 'print "perl $]"' 2>/dev/null
}

# --- DTU tools --------------------------------------------------------------

# Shared failure triage for the two NetMHC tools.
#
# Both exit 0 on failure, and both echo the requested allele back inside their
# own parameter banner. A check that greps the whole output for the allele
# therefore PASSES on a tool that produced nothing at all -- which is exactly
# what happened: netMHCpan was reported as "predicted 3 peptide-allele rows"
# while its data directory was missing and it had produced no predictions.
#
# So: match only real result rows, which begin with a position number followed
# by the allele, and name the two failure modes explicitly.
# A short TMPDIR for the NetMHC* tools.
#
# These binaries build their scratch path into a fixed-size buffer, and its
# size changes between sub-releases: 4.2b tolerated a TMPDIR of 63 characters,
# 4.2f only 33 (bisected on 4.2f -- 33 works, 34 aborts with "*** buffer
# overflow detected ***: terminated"). NetMHCIIpan 4.3k showed no limit at 70.
#
# Only TMPDIR matters; the input file may sit at any depth (verified by running
# every short/long combination of the two). The verify work directory is
# $VEDA_HOME/tmp/verify-NNNNNN, which is 34 characters for a plain ~/.veda, so
# passing it straight to the tool overflowed by one character on essentially
# every machine -- and the doctor then reported a perfectly good NetMHCpan as
# "crashed: path too long". Hand the tool a short directory of its own, which
# stays 20 characters however long $VEDA_HOME happens to be.
veda::_netmhc_tmpdir() {
    mktemp -d /tmp/veda-nmp.XXXXXX 2>/dev/null
}

veda::_netmhc_diagnose() {
    local out=$1 tmp=${2:-}
    if printf '%s' "$out" | grep -q 'buffer overflow'; then
        # The ceiling is sub-release specific, so report the length actually
        # used instead of a single number that is wrong for half the releases.
        echo "crashed: buffer overflow building a scratch path (TMPDIR was ${#tmp} characters; NetMHCpan 4.2f accepts at most 33)"
        return 0
    fi
    if printf '%s' "$out" | grep -q 'Unable to open'; then
        local f
        f=$(printf '%s' "$out" | grep -m1 'Unable to open' | sed 's/.*file //')
        echo "data files missing (${f##*/resources/tools/}); re-run: ./install.sh --only tools --force"
        return 0
    fi
    echo "ran but produced no prediction rows"
    return 0
}

veda::_t_netmhcpan() {
    local d="$VEDA_TOOLS_DIR/netMHCpan-4.2" w=$VEDA_VERIFY_WORK
    [[ -x "$d/netMHCpan" ]] || skip "not installed" || return 77
    local out n t
    t=$(veda::_netmhc_tmpdir) || t=$w
    out=$(cd "$d" && TMPDIR="$t" ./netMHCpan -p "$w/pep9.txt" -a HLA-A02:01 2>&1) || true
    [[ "$t" != "$w" ]] && rm -rf "$t"

    # A real row looks like:  1 HLA-A*02:01  SIINFEKLL  SIINFEKLL  0 ...
    n=$(printf '%s' "$out" | grep -cE '^[[:space:]]*[0-9]+[[:space:]]+HLA-[A-Z]\*[0-9]' || true)
    if (( n == 0 )); then
        veda::_netmhc_diagnose "$out" "$t"
        return 1
    fi
    echo "predicted $n peptide-allele rows"
}

veda::_t_netmhciipan() {
    local d="$VEDA_TOOLS_DIR/netMHCIIpan-4.3" w=$VEDA_VERIFY_WORK
    [[ -x "$d/netMHCIIpan" ]] || skip "not installed" || return 77
    local out n t
    t=$(veda::_netmhc_tmpdir) || t=$w
    out=$(cd "$d" && TMPDIR="$t" ./netMHCIIpan -f "$w/pep15.fa" -a DRB1_0101 2>&1) || true
    [[ "$t" != "$w" ]] && rm -rf "$t"

    # A real row looks like:  1  DRB1_0101  AAGIGILTVILGVLL  3  IGILTVILG ...
    # The banner also contains "DRB1_0101", so the position prefix is what
    # distinguishes a result from an echo of the request.
    n=$(printf '%s' "$out" | grep -cE '^[[:space:]]*[0-9]+[[:space:]]+DRB1_' || true)
    if (( n == 0 )); then
        veda::_netmhc_diagnose "$out" "$t"
        return 1
    fi
    echo "predicted $n MHC-II binding rows"
}

# Cluster twenty peptides, rather than ask the wrapper for its usage text.
#
# -h proved only that Perl could parse the script. GibbsCluster also needs a
# data/ payload -- blosum62.freq_rownorm and friends -- that ships separately
# from the wrapper and the binary. Without it the run still prints "Clustering
# complete!", then divides by zero and writes a cluster file holding nothing
# but its header. A check that stops at -h calls that installation healthy.
veda::_t_gibbs() {
    local d="$VEDA_TOOLS_DIR/gibbscluster-2.0" w=$VEDA_VERIFY_WORK
    [[ -f "$d/GibbsCluster-2.0e_SA.pl" ]] || skip "not installed" || return 77
    [[ -x "$d/bin/gibbs_cluster_1.2.2_DB.Linux_x86_64" ]] \
        || { echo "core binary missing or not executable"; return 1; }

    local out="$w/gibbs" log="$w/gibbscluster.log"
    rm -rf "$out"; mkdir -p "$out"
    ( cd "$d" && GIBBS="$d" timeout 300 perl GibbsCluster-2.0e_SA.pl \
        -f "$w/pep20.txt" -g 1 -P chk -R "$out" ) >"$log" 2>&1 || true

    local ds rows
    ds=$(find "$out" -name '*.ds.out' -print -quit 2>/dev/null)
    [[ -n "$ds" ]] || { echo "wrote no cluster file: $(veda::_last_line "$log")"; return 1; }

    # EVERY line of a .ds.out starts with a literal "G", the header included
    # ("G Gn  Num   Sequence  Core ..."). What marks a data row is the group
    # NUMBER in the second column, so the digit has to be anchored after that
    # G. Matching a leading digit counted zero rows on a flawless run -- and
    # the check only looked correct while the tool was genuinely broken, so
    # the first install that fixed the tool was the one that exposed this.
    rows=$(grep -cE '^G[[:space:]]+[0-9]' "$ds" 2>/dev/null || true)
    if (( rows == 0 )); then
        local miss
        miss=$(grep -oE 'Unable to open\(r\) file [^ ]+' "$log" | head -1 || true)
        if [[ -n "$miss" ]]; then
            echo "clustered nothing -- its data/ payload is missing ($miss);" \
                 "re-stage the tool from the original download"
        else
            echo "clustered nothing: $(veda::_last_line "$log")"
        fi
        return 1
    fi
    echo "clustered $rows of 20 peptides"
}

# Build a logo from an alignment, rather than ask for usage text.
#
# Seq2Logo is step 4's output stage, and its failure mode is to exit non-zero
# with the matrix unwritten -- which -h cannot see.
veda::_t_seq2logo() {
    local d="$VEDA_TOOLS_DIR/seq2logo-2.2" w=$VEDA_VERIFY_WORK
    [[ -f "$d/Seq2Logo.py" ]] || skip "not installed" || return 77
    local py; py=$(env_python veda-ui)
    [[ -x "$py" ]] || { echo "interpreter missing: $py"; return 1; }

    local base="$w/logo" log="$w/seq2logo.log"
    rm -f "$base".* "${base}"_freq.mat
    ( cd "$d" && timeout 300 "$py" Seq2Logo.py -f "$w/msa9.fa" -o "$base" ) >"$log" 2>&1 || true

    [[ -s "$base.txt" ]] \
        || { echo "wrote no weight matrix: $(veda::_last_line "$log")"; return 1; }
    # Rows are "<position> <consensus residue> <20 scores>"; two header lines.
    local pos; pos=$(grep -cE '^[[:space:]]*[0-9]+[[:space:]]+[A-Z]' "$base.txt" || true)
    (( pos > 0 )) || { echo "weight matrix holds no positions"; return 1; }
    local logo=""; [[ -s "$base.eps" ]] && logo=" + logo"
    echo "$pos-position matrix from 20 nonamers$logo"
}

veda::_t_deeploc() {
    local b; b=$(env_bin veda-ui deeploc2)
    [[ -x "$b" ]] || skip "not installed in veda-ui" || return 77
    # --help only, deliberately. The other tools here are checked by running
    # them on a fixture; DeepLoc is not, because its first real prediction
    # downloads several GB of ESM weights, and a health check has no business
    # doing that to someone's connection or disk. The message says what this
    # did and did not prove, so the tick is not read as "predictions work".
    local out; out=$("$b" --help 2>&1 | head -5)
    printf '%s' "$out" | grep -qiE 'usage|deeploc|fasta' \
        || { echo "deeploc2 --help failed: $(printf '%s' "$out" | tail -1)"; return 1; }
    echo "console script loads; no prediction run (first one fetches ~GB of ESM weights)"
}

# --- Raghava-lab predictors -------------------------------------------------

# These all share a shape: python <script> -i <fasta> -o <out>, run from the
# tool's own directory, each on the interpreter whose scikit-learn matches its
# model pickles.
#
# This runs a REAL prediction and insists on getting rows back. It used to
# check `-h` instead, which was worthless: every one of these scripts parses
# its arguments, prints its banner and prints help perfectly well with a model
# it cannot load. For months the installer reported all five as working while
# four of them could not predict at all, because scikit-learn 1.3 changed the
# decision-tree node struct and the pinned version had drifted past it. A
# prediction is the only check that distinguishes "imports" from "works".
#
# Takes any extra flags for the tool after the interpreter.
veda::_t_raghava() {
    local dir=$1 script=$2 py=$3; shift 3
    local d="$VEDA_TOOLS_DIR/$dir" w=$VEDA_VERIFY_WORK
    [[ -f "$d/$script" ]] || { skip "not installed"; return 77; }
    [[ -x "$py" ]] || { echo "interpreter missing: $py"; return 1; }

    local out="$w/$dir.csv" log="$w/$dir.log"
    rm -f "$out"

    # -I keeps the tool's own directory off sys.path: several of these ship a
    # stray json.py / typing.py that would shadow the stdlib. The shim lives
    # outside the tool directory for that same reason.
    #
    # The interpreter's own bin/ goes on PATH because il4pred2.py line 143
    # spawns a bare "python3" for feature generation rather than reusing
    # sys.executable; without this it picks up whatever python3 comes first on
    # the user's PATH. On Python 3.13+ that fails deep inside its bundled
    # Pfeature, which calls csv.writer(delimiter='\n') -- accepted through
    # 3.12, a ValueError from 3.13 (checked on 3.9-3.14). The tool surfaces it
    # only as "ERROR: Feature generation failed". The same PATH gives blastp.
    ( cd "$d" && PATH="$(dirname "$py"):$PATH" \
        timeout 600 "$py" -I "$w/shim.py" "$script" \
            -i "$w/pep.fa" -o "$out" "$@" ) >"$log" 2>&1

    if [[ ! -s "$out" ]]; then
        local skv; skv=$("$py" -s -c 'import sklearn; print(sklearn.__version__)' 2>/dev/null)
        if grep -qi 'node array from the pickle has an incompatible dtype' "$log"; then
            echo "model will not unpickle on scikit-learn ${skv:-?} (needs a different pin)"
        elif grep -qiE "No module named '?sklearn\.(ensemble\.forest|externals)" "$log"; then
            echo "model predates this scikit-learn API (${skv:-?}): $(grep -ohiE "No module named '[^']+'" "$log" | head -1)"
        else
            echo "produced no predictions: $(grep -viE '^\s*$|^#|^ *$' "$log" | tail -1)"
        fi
        return 1
    fi

    # A header-only CSV is not a prediction.
    local rows=$(( $(wc -l <"$out") - 1 ))
    (( rows > 0 )) || { echo "wrote only a header row, no predictions"; return 1; }
    echo "$rows predictions on scikit-learn $("$py" -s -c 'import sklearn; print(sklearn.__version__)' 2>/dev/null)"
}

# The flags are each tool's own; they differ, and -d 2 everywhere means "report
# negatives too" so the fixture's three peptides always come back as rows
# whatever the scores are. A single-sequence fixture must NOT be used: these
# scripts build a 1-D feature array from it and sklearn rejects it with
# "Expected 2D array, got 1D array instead".
veda::_t_algpred()    { veda::_t_raghava algpred2         algpred2.py    "$(env_python veda-tools)" -t 0.3  -m 1 -d 2; }
veda::_t_toxinpred()  { veda::_t_raghava toxinpred2       toxinpred2.py  "$(env_python veda-tools)" -t 0.6  -m 1 -d 2; }
veda::_t_il2pred()    { veda::_t_raghava il2pred-main     il2pred.py     "$(env_python veda-il2)"   -t 0.38 -j 1 -m 1 -d 2; }
veda::_t_il4pred()    { veda::_t_raghava il4pred2-main    il4pred2.py    "$(env_python veda-tools)" -t 0.5  -s 1 -j 1 -d 2; }
veda::_t_ifnepitope() { veda::_t_raghava ifnepitope2-main ifnepitope2.py "$(env_python veda-ifn)"   -t 0.5  -s 1 -j 1 -d 2; }

# --- DeepTMHMM / Docker -----------------------------------------------------

# Import only, deliberately -- and the message says so.
#
# The two ways to make this a real check both cost more than a health check
# should: cloud mode would upload the fixture to a third party and sit in
# BioLib's queue for minutes, and local mode would pull 7.66 GB on a machine
# that has not cached the app image. The DeepTMHMM image check below reports
# which of those a local run would face.
veda::_t_biolib() {
    local py ver
    py=$(env_python veda-tmhmm)
    [[ -x "$py" ]] || { echo "veda-tmhmm missing"; return 1; }
    ver=$("$py" -I -c 'import biolib; print(getattr(biolib, "__version__", "ok"))' 2>&1 | tail -1) \
        || { echo "biolib will not import"; return 1; }
    [[ -n "$ver" ]] || { echo "biolib will not import"; return 1; }
    echo "pybiolib $ver imports; no prediction run (would queue on BioLib or pull the image)"
}

veda::_t_image() {
    local image=$1
    have docker || { skip "docker not installed"; return 77; }
    docker info >/dev/null 2>&1 || { skip "docker daemon not reachable"; return 77; }
    if docker image inspect "$image" >/dev/null 2>&1; then
        docker image inspect "$image" --format '{{.Size}}' 2>/dev/null \
            | awk '{printf "%.1f GiB local\n", $1/1073741824}'
        return 0
    fi
    skip "image not pulled"; return 77
}

veda::_t_vaxign_image() { veda::_t_image "e4ong1031/vaxign-ml:latest"; }

# The half of Vaxign-ML that is not the image.
#
# The container holds the models and the runtime; the entry scripts live on
# the host and are bind-mounted in, from a repo the tools stage clones. So a
# present image proves nothing on its own -- with the repo missing, step 7
# fails while the image check still reports several GB sitting happily in
# Docker. Keep them as two separate lines so the report says which half is
# missing.
#
# No prediction is run here: a real Vaxign-ML run is minutes of BLAST and
# feature building, and may need sudo for Docker.
veda::_t_vaxign_wrapper() {
    local d="$VEDA_TOOLS_DIR/Vaxign-ML-docker"
    [[ -d "$d" ]] || skip "not installed" || return 77
    [[ -f "$d/VaxignML.sh" ]] || {
        echo "incomplete: VaxignML.sh missing from $d --" \
             "./install.sh --only tools --only-tool vaxign --force"
        return 1
    }
    # virus_predict.py and model/ are the virus organism path only; a bacterial
    # run never touches them, so say so rather than failing the whole check.
    local note=""
    [[ -f "$d/virus_predict.py" ]] || note="; no virus_predict.py (gram+/gram- only)"
    [[ -d "$d/model" ]] || note="$note; no model/ (virus path needs it)"
    echo "VaxignML.sh present$note"
}
# Whether DeepTMHMM's local mode would have to download before it could run.
#
# This check used to report "no public image exists", which was true of Docker
# Hub -- `biolib/dtu-deeptmhmm` answers "denied / unauthorized" -- but it read
# as "local mode is unavailable", and that is wrong. pybiolib fetches the app
# image itself when the worker passes machine="local", so local mode works on
# any machine with Docker. What differs is only the first run: measured here,
# 7.66 GB and about ten minutes, after which no run transfers anything.
#
# So this is never a failure. It answers one question -- pull first, or not?
#
# Matched by the app image's repository name rather than a layer ID, because
# an ID pins one published version and names nothing on a machine that cached
# a different one. The name is config.TMHMM_LOCAL_IMAGE_PREFIX; keep the two
# in step.
veda::_t_tmhmm_image() {
    have docker || { skip "no docker, so local mode is out; cloud mode is unaffected"; return 77; }
    docker info >/dev/null 2>&1 \
        || { skip "docker daemon unreachable, so local mode is out; cloud mode is unaffected"; return 77; }

    local app="biolib.com/app-8eca694a-fe5f-429d-836e-cde55d3341de"
    local size
    size=$(docker images --format '{{.Repository}} {{.Size}}' 2>/dev/null \
           | awk -v a="$app" '$1 == a { print $2; exit }') || true
    if [[ -n "$size" ]]; then
        echo "app image cached ($size); local mode runs without downloading"
        return 0
    fi
    # The image ID tmhmm_local_worker.py hardcodes, in case only that is cached.
    if docker image inspect f18bfda34274 >/dev/null 2>&1; then
        echo "app image cached (f18bfda34274); local mode runs without downloading"
        return 0
    fi
    skip "not cached; local mode downloads ~7.7 GB once, cloud mode needs nothing"
    return 77
}

veda::_t_launcher() {
    # The command is named after VEDA_HOME, so a trial install in
    # ~/.veda-test is called `veda-test` and does not clobber a real `veda`.
    # This check must use the same name the launcher stage generated, not a
    # hardcoded "veda".
    local cmd=${VEDA_CMD:-veda}
    [[ -x "$VEDA_HOME/bin/$cmd" ]] || { echo "launcher missing: $VEDA_HOME/bin/$cmd"; return 1; }
    if [[ -L "$HOME/.local/bin/$cmd" ]]; then
        echo "$VEDA_HOME/bin/$cmd (+ ~/.local/bin/$cmd)"
    else
        echo "$VEDA_HOME/bin/$cmd"
    fi
}

# --- report -----------------------------------------------------------------

veda::_verify_report() {
    printf '\n'
    printf '   %s%d passed%s, %s%d failed%s, %s%d unavailable%s\n' \
        "$C_GREEN" "$VEDA_CHK_PASS" "$C_RESET" \
        "$( ((VEDA_CHK_FAIL)) && printf '%s' "$C_RED" || printf '%s' "$C_DIM")" "$VEDA_CHK_FAIL" "$C_RESET" \
        "$C_YELLOW" "$VEDA_CHK_SKIP" "$C_RESET"

    if (( VEDA_CHK_SKIP > 0 )); then
        printf '\n   %sUnavailable steps%s (VEDA runs; these stay greyed out):\n' "$C_BOLD" "$C_RESET"
        local row
        for row in "${VEDA_CHK_REPORT[@]}"; do
            IFS='|' read -r st _cls label detail <<<"$row"
            [[ "$st" == SKIP ]] && printf '     ○ %-22s %s\n' "$label" "$detail"
        done
    fi

    if (( VEDA_CHK_FAIL > 0 )); then
        printf '\n   %sFailures%s:\n' "$C_BOLD$C_RED" "$C_RESET"
        local row
        for row in "${VEDA_CHK_REPORT[@]}"; do
            IFS='|' read -r st _cls label detail <<<"$row"
            [[ "$st" == FAIL ]] && printf '     ✘ %-22s %s\n' "$label" "$detail"
        done
        printf '\n   Full log: %s\n' "${VEDA_LOG:-<none>}"
        return 1
    fi

    log_ok "verification complete"
    return 0
}
