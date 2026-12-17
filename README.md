### FieldMate

Sales Force Automation for field sales teams - offline-first PWA on Frappe and ERPNext

### Installation

You can install this app using the [bench](https://github.com/frappe/bench) CLI:

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app $URL_OF_THIS_REPO --branch main
bench install-app fieldmate
```

### Supported versions

| Frappe / ERPNext | Status |
|---|---|
| v15 | Supported |
| v16 | Supported |
| v17 | Not supported |

ERPNext is required. HRMS and India Compliance are optional: the app uses them when they are
installed and works without them. The test suite runs against `version-15` and `version-16` in CI,
and both must pass. The differences between the two hosts live in `fieldmate/compat.py`. See
`docs/DECISIONS.md`, ADR-035.

On v16 the Desk sidebar for FieldMate is the grouped one in `fieldmate/sidebar/`. On v15 the
workspaces are nested under the FieldMate workspace instead.

### Contributing

This app uses `pre-commit` for code formatting and linting. Please [install pre-commit](https://pre-commit.com/#installation) and enable it for this repository:

```bash
cd apps/fieldmate
pre-commit install
```

Pre-commit is configured to use the following tools for checking and formatting your code:

- ruff
- eslint
- prettier
- pyupgrade

### License

mit
