# Sphinx builds the versioned documentation site

The docs site on GitHub Pages needs a version selector, like Django's. It is built with Sphinx and pydata-sphinx-theme's version switcher, with one folder per release, `/dev/` from main and a `/stable/` alias.

## Considered options

- **Zensical**, which builds the combu docs: rejected for now, because it has no versioning or version selector yet. Revisit once it does.
- **Material for MkDocs + mike:** rejected, because Material for MkDocs reaches end of life in May 2027.
