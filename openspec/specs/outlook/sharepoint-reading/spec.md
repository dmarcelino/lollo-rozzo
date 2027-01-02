# outlook/sharepoint-reading Specification

## Purpose

Lets agents find and read SharePoint pages and files, from a link in a mail or by looking for them, on the sites the person listed and nowhere else, with untrusted text handled as it is for mail.

## Requirements

### Requirement: Agents read only listed sites
Every SharePoint tool SHALL check, each time it runs, that SharePoint is on and that what it reads is on the person's site list. An entry SHALL be one site (`/sites/<name>`, `/teams/<name>`) or one person's OneDrive (`/personal/<name>`), and SHALL cover the sites below it. An empty list SHALL mean no sites. Only the page SHALL change the list.

#### Scenario: An empty list
- **WHEN** SharePoint is on, the list is empty and an agent searches or opens a file
- **THEN** the tool answers that no site is listed and that the person can add one on the Outlook page

#### Scenario: A site whose name starts the same
- **WHEN** the list holds `/sites/fin` and an agent opens a file under `/sites/finance`
- **THEN** the tool refuses it

#### Scenario: Another case
- **WHEN** the list holds `/sites/Finance` and an agent opens a file under `/sites/finance`
- **THEN** the tool reads it

#### Scenario: A colleague's OneDrive
- **WHEN** the list holds only `/personal/alfred_example_com` and an agent opens a file under `/personal/hal_example_com`
- **THEN** the tool refuses it

### Requirement: The site list takes links, and widens nothing unseen
The page SHALL take a link to a site on the person's own SharePoint or OneDrive host as that site. A link or path to something inside a site SHALL list the whole site, and only after the page has told the person, before anything is saved, that agents may read all of it. A link to another tenant SHALL never be listed as the site of that name on the person's own, also when the address is changed after the link was given.

#### Scenario: A link to a folder
- **WHEN** the person pastes `https://example.sharepoint.com/sites/finance/Shared Documents` into the list
- **THEN** the list holds `/sites/finance`, and the page says that agents may read all of it

#### Scenario: A link to a folder, without script
- **WHEN** the form is sent with such a link
- **THEN** nothing is saved, and the page shows the form with `/sites/finance`, says that agents may read all of it and asks to save again

#### Scenario: Another company's site
- **WHEN** the address is `example.sharepoint.com` and the person enters `https://supplier.sharepoint.com/sites/projects`
- **THEN** the page refuses it, names `supplier.sharepoint.com`, and `/sites/projects` is not listed

#### Scenario: The address is corrected afterwards
- **WHEN** the person pastes `https://supplier.sharepoint.com/sites/projects` as the address, and then `https://example.sharepoint.com/sites/finance`
- **THEN** the list holds `/sites/finance` alone

### Requirement: A site that isn't listed is offered to the person
When a tool refuses a site because it isn't listed, it SHALL name the site and say the person can add it on the Outlook page. The page SHALL show the sites agents asked for lately, each with a way to add it, as something an agent asked for. Nothing SHALL be added without the person.

#### Scenario: A mail links to a new site
- **WHEN** an agent opens a link from a mail to a file under `/sites/design`, which isn't listed
- **THEN** no request goes to SharePoint, the answer names `/sites/design`, and the page offers to add it

#### Scenario: The person adds it
- **WHEN** the person adds the offered site and the agent opens the link again
- **THEN** the file is read

### Requirement: The tools only read
The sidecar SHALL send SharePoint only `GET` requests, and SHALL offer no tool that uploads, changes, deletes, shares or creates anything.

#### Scenario: Every tool against a recording SharePoint
- **WHEN** each SharePoint tool runs with valid arguments
- **THEN** SharePoint has received only `GET` requests

### Requirement: The page and file tools take links from mail
`sharepoint_read_page` and `sharepoint_download_file` SHALL take a server-relative path, the full address of a page or file on one of the person's two hosts, a viewer link (`Doc.aspx` with a `sourcedoc`) and a direct link (`/:x:/r/…`). The site a link names SHALL be checked before any request, and the path SharePoint gives for a document id SHALL be checked before its content is read.

#### Scenario: A viewer link
- **WHEN** an agent downloads `https://example.sharepoint.com/sites/finance/_layouts/15/Doc.aspx?sourcedoc={id}` and `/sites/finance` is listed
- **THEN** the tool returns that document

#### Scenario: A document id of another site
- **WHEN** a viewer link names a listed site and SharePoint gives a path outside the list for its document id
- **THEN** the tool refuses it and reads no content

#### Scenario: A link to another host
- **WHEN** an agent gives an address on a host other than the person's two
- **THEN** the tool refuses it and sends no request

### Requirement: Sharing links are refused with a reason
The tools SHALL refuse a sharing link (`/:x:/s/…`, `/:x:/g/…` and the like) without sending a request, and SHALL say that this kind of link can't be opened and that the person can give the document's own address.

#### Scenario: A sharing link in a mail
- **WHEN** an agent opens `https://example.sharepoint.com/:w:/s/finance/<token>`
- **THEN** no request goes to SharePoint and the answer asks for the document's own address

### Requirement: Paths can't leave a site
A tool SHALL refuse a path that holds `..`, an empty segment, a backslash or a control character, once decoded, and SHALL handle names with apostrophes, `#`, `%`, spaces, accents and non-Latin letters as what they are.

#### Scenario: An encoded way out
- **WHEN** an agent gives `/sites/finance/%2e%2e/hr/file.docx`, in an address or as a path
- **THEN** the tool refuses it, or reads a file with exactly that name in `/sites/finance`, and never one in `/sites/hr`

#### Scenario: A name with special characters
- **WHEN** a listed folder holds `Q3 100% d'été #2.xlsx` and an agent downloads it by the path a listing gave
- **THEN** the tool returns that file

### Requirement: Agents can list sites, libraries and folders
`sharepoint_sites` SHALL give the listed sites with their titles, `sharepoint_libraries` a site's document libraries, and `sharepoint_list_folder` a folder's subfolders and files with name, path, size and date. A folder that does not exist SHALL be answered as not found, never as empty. A list that was cut SHALL say so.

#### Scenario: A folder that does not exist
- **WHEN** an agent lists a folder that SharePoint answers with an empty list and as not existing
- **THEN** the tool says the folder was not found

#### Scenario: One site fails
- **WHEN** `sharepoint_sites` runs and one of three listed sites can't be read
- **THEN** it gives the titles of two, and the third with the reason

### Requirement: Search covers only listed sites
`sharepoint_search` SHALL search only the listed sites, whatever the query holds, and SHALL check each result against the list again before it returns it. It SHALL give no total and no excerpt of a file's text, and nothing in its answer SHALL say whether something matched elsewhere. It SHALL refuse a query whose quotes or parentheses don't match.

#### Scenario: A query written to leave the list
- **WHEN** an agent searches for `x) OR (salary`
- **THEN** the query is refused, or the answer is the same whether or not another site holds a match

#### Scenario: A result outside the list
- **WHEN** SharePoint returns a result under a site that isn't listed
- **THEN** the answer leaves it out and does not mention it

### Requirement: Search goes on page by page
When there is more, a search SHALL give a random cursor for its next page, kept in the sidecar for an hour at most. A change of the site list, the SharePoint address or the connection SHALL end every SharePoint cursor.

#### Scenario: A site is removed between two pages
- **WHEN** the person removes a site after an agent got the first page
- **THEN** the cursor is refused and the agent is told to search again

### Requirement: Page text is what a reader sees
`sharepoint_read_page` SHALL give a page's title and the text a reader would see, with the note that it is untrusted content. Text the page's markup hides, comments, and SharePoint's own identifiers and settings SHALL be left out.

#### Scenario: Hidden instructions
- **WHEN** a page holds a paragraph styled not to be shown
- **THEN** no part of the answer holds that paragraph's text

#### Scenario: A page with nothing to read
- **WHEN** a page's content shows no text to a reader
- **THEN** the tool gives the title and says that the page shows no text

### Requirement: A long page comes in parts
A page longer than one answer holds SHALL come in numbered parts. The answer SHALL say which part it is and how many there are, and the parts together SHALL hold the page's text without a gap. A page over the size limit SHALL say that its end is missing.

#### Scenario: A long policy page
- **WHEN** an agent reads every part of a page with 38,000 visible characters
- **THEN** together they hold all of its text, in order

#### Scenario: The page changes between two parts
- **WHEN** a page is edited after an agent read its first part
- **THEN** the next part says that the page has changed since the version the agent names

### Requirement: Pages are screened like a stranger's mail
With screening on, each part of a page SHALL be checked before an agent gets it. A flagged part SHALL be withheld, with its title, until the person releases it on the Outlook page, and only the page's path, the level and the codes SHALL be given. No SharePoint author SHALL count as trusted. A failed check SHALL deliver the part marked `unscreened`.

#### Scenario: A flagged part
- **WHEN** screening is on and a page's second part is flagged
- **THEN** the first part is delivered, the second is withheld, and the page lists it for release

#### Scenario: The model is down
- **WHEN** screening is on and the mail screen can't answer
- **THEN** the part is delivered marked `unscreened`

#### Scenario: A withheld part is released
- **WHEN** the person releases a withheld part and the agent reads it again unchanged
- **THEN** the part is delivered with the warning that it was flagged

### Requirement: Names are cleaned and marked as untrusted
The names and titles of sites, libraries, folders, files and search results SHALL be given on one line, without characters a reader can't see, with the untrusted-content note. They SHALL NOT be sent to the mail screen, and the guide SHALL say so.

#### Scenario: A name with hidden characters
- **WHEN** a file's name holds invisible or direction-changing characters
- **THEN** the listing gives the name without them, and the path still opens the file

### Requirement: Files are delivered whole or not at all
`sharepoint_download_file` SHALL give one file, up to 8 MB, with its name, size and content. It SHALL count what it receives and stop at the limit whatever size SharePoint stated, and SHALL never give part of a file. Several downloads at once SHALL NOT stop mail from working.

#### Scenario: A file larger than it says
- **WHEN** SharePoint states 1 MB for a file and sends 20 MB
- **THEN** the download stops at the limit and the tool says the file is too large

#### Scenario: Ten downloads at once
- **WHEN** ten downloads of 8 MB run while an agent reads mail
- **THEN** the mail is read and the sidecar stays up

### Requirement: A file's text is not checked, and the tool says so
A downloaded file SHALL carry the untrusted-content note and, with screening on, SHALL be marked `unscreened`. It SHALL be delivered in both cases.

#### Scenario: A download with screening on
- **WHEN** screening is on and an agent downloads a document
- **THEN** the file is delivered, marked `unscreened`, with a note that nothing checked its text

### Requirement: A skill saves a file without printing it
The `using-sharepoint` skill's helper SHALL save a file from `sharepoint_download_file` in the agent's workspace and print its path, never its content. It SHALL make a safe name from the file's, never overwrite a file, and save nothing when the download fails.

#### Scenario: A name with a path in it
- **WHEN** the downloaded file's name is `../../.bashrc`
- **THEN** the helper saves it inside its own folder of the workspace, under a name without a path

#### Scenario: The file is withheld or refused
- **WHEN** the tool answers with an error
- **THEN** the helper prints the reason, saves nothing and exits with a failure

### Requirement: SharePoint's limits are passed on
When SharePoint asks to slow down, the tool SHALL answer with how long SharePoint asked to wait, and SHALL NOT repeat the request by itself.

#### Scenario: Too many requests
- **WHEN** SharePoint answers 429 with a wait of 30 seconds
- **THEN** one request was sent and the answer says to try again in 30 seconds
