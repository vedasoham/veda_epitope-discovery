"""The tool invocation layer: one module per external tool.

A worker builds a command line, runs it, writes a log, and watches a stop
file. It knows nothing about HTTP, jobs or projects -- it is handed paths and
returns a boolean -- which is what makes it the same code under Streamlit and
under FastAPI.

Workers run in a process group of their own (see services/cancel.py). Several
of these tools are not the program they appear to be: NetMHCpan is a tcsh
wrapper, Vaxign-ML a shell script that runs Docker, GibbsCluster a Perl
script that forks. Signalling the group rather than the child is the only
thing that actually stops them.
"""
