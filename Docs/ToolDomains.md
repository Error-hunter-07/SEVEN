# Scoped extensions

## Text workspace

Use list_directory, read_file and create_file with one-time approval under ~/.seven/workspace. Try “Create a file named ideas.md containing Project ideas”. Only flat ASCII .txt and .md names are accepted. Files cannot be overwritten. Listing returns up to 40 names from the first 1,000 entries. Reads return at most 1,200 bytes and writes accept up to 2,000 characters. No deletion, arbitrary paths or shell access.

File content can enter model context and stored history. Do not approve sensitive documents. The workspace assumes a trusted local account and is not a sandbox against concurrent hostile local filesystem changes. A failed write may leave an incomplete file. Review it before choosing a new filename.
