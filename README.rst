kanshinator
===========

Tool to configure kanshi using configuration files in **TOML** format instead of
**scfg**, with a couple of configuration enhancements:

* Match outputs based on ident

  - An ident is a concatenation of "make", "model", and "serial"
  - Match using regex e.g. ".*Samsung.*" instead of "DP-10":w

* Auto-position

  - Sets up outputs ordered left-to-right, in the order they are defined in
    the configuration