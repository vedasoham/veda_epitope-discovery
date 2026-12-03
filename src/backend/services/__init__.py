"""Logic lifted out of `src/main.py`.

Everything here is pure Python: no Streamlit import, no module-level state
belonging to a project, no `st.session_state`. Inputs are arguments, failures
are exceptions or returned reports, and progress is a callback. The caller
decides how any of it is displayed.

It exists because that logic was trapped. `src/main.py` is one 4,600-line
script in which the rules for building a strong-binder set sit between an
`st.multiselect` and an `st.success`, which means they cannot be unit tested,
cannot be called from anywhere else, and are re-executed top to bottom on
every click. The FastAPI migration needs to call them from a request handler;
this package is what it will call, and what the Streamlit app already calls
in the meantime, so there is one implementation rather than two.
"""
