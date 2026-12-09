"""spec2topo - analog specification (Markdown) to topology netlist, driven by an LLM (Gemma 4).

Stages implemented: A1 knowledge, A2 specification analyst, A3 system architect,
A4 reference model, A10 topology. The output is a validated handoff package per
analog block for the downstream sizing / verification / layout agents.
"""
__version__ = "0.1.0"
