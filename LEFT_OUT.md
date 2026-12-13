# What was left out

The export copies an explicit list of files. Everything else stays private.

| Left out | Why |
| --- | --- |
| Queue server, store, scanner, dispatcher and runner | Tied to one machine setup and to the other packages; does not stand alone yet |
| The unattended loop, its command line and its verify and merge lanes | Same |
| Agent launchers, model catalog, budget tracking, chat, board and web pages | Same |
| Shared memory service and editor extension | Separate concerns |
| Merge gate, mail between agents | Spun out as their own projects: exact-merge-gate, git-relay-mail |
| Directives, notes, state, mail data and configuration | Private working records |
| Whole-repository architecture tests | They check the layout of the private repository |
| Settings schema | Describes features that are not exported |
| Comments and docstrings | Private working history; each module keeps a one-line summary |
| A few definitions and tests | They depend on things that are not exported |
| Port interfaces and their fakes | Their contract tests need the unexported loop |

Some names in the copied source were replaced with neutral ones (people, machines,
accounts and local paths). The replacements are listed in the export manifest and
counted on every export.
