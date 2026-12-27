# Using Datalyst

The app opens on a chat. Everything else (Data, Tables, Memory, Connect AI tools and the admin pages) is under **Settings**, in the menu with your name.

## Asking questions

Type a question, or attach files with **+** and ask about them. If you can use several data sources, leave the picker next to the chat box on **Auto** and Datalyst finds the right one, or pick one yourself. Your last pick is remembered in this browser. Your earlier chats are on the left. A chat is named after its first question; rename or delete it in the chat options (**…** above the chat).

An answer starts with a few sentences that say [in plain English](#answers-in-plain-english) what the data shows. Below it is a number for one value, a table for more, and a chart for changes over time and for totals per group, such as sales by region. The buttons above it switch between **Table**, **Line**, **Bars** and **Pie**, as far as they suit the rows. Amounts of very different sizes, such as revenue and number of orders, are drawn below each other, each with its own scale. You can also ask for one ("sales by region as a pie chart", "as a table", "without a chart"). Under it you can mark it right or wrong, listen to it, or download it as CSV. **Query and details** (**…**) shows the query and how the answer was made. Admins can also **Save as example** there, so similar questions reuse the query.

With **Auto**, the answer says which source it came from. When it isn't clear, Datalyst first shows the source it thinks is right and the others you may mean; nothing runs until you choose. The chat then stays on that source.

A chat takes one message at a time. Press **Stop** to cancel an answer.

### Answers in plain English

"Sales went up by 12% to 4.2 million": the text at the top of an answer says what the rows show, always in English. It is also what **Listen** reads.

The AI model writes it from the rows of the answer. So that you can rely on the numbers, Datalyst calculates totals, shares and changes itself, and checks each number in the text against the data. A text with a number that isn't there is not shown. The rows are always below it, to compare. Check important answers there: a right number could still be put with the wrong name.

When the query leaves out some of the data without being asked to, such as cancelled orders, the text says so. If you don't want that, say it in the chat: "count all orders".

There is no text when nothing was found, when an admin [turned it off](#what-the-ai-model-sees), when the source's privacy choice forbids it, or when the AI model fails or takes too long.

### Telling it how to answer

You can say which table or column to use ("take the country from `cust_addr`"), or how to work something out ("net revenue is the total minus a 10% fee"). This holds for the rest of the chat, and a newer instruction replaces an older one. If the table or column doesn't exist, Datalyst says so.

## Seeing what is in your data

The **Tables** page lists the tables and columns of each data source you can use, with their descriptions. It also shows how tables are linked and what your company's business terms mean. Only admins can change these.

## Memory

Memory is private to each person.

- **In a chat**, Datalyst sees your last six questions, so "and by month?" works.
- **Across chats**, it keeps what you ask it to: "remember that revenue means paid orders", "from now on show amounts in EUR", "forget the EUR thing". You can also add and remove these on the **Memory** page, for one data source or all of them.

Each person can keep 50 memories. Text that looks like a password, key or card number is never saved as a memory.

## Voice

Press the microphone, speak, and send. Datalyst shows what it heard and answers it.

- **Listen** under an answer reads a short summary in English. To have spoken questions answered aloud, turn on **Read answers aloud** in the chat options (**…** above the chat).
- The voice is a natural one that runs on your server, so what it reads goes nowhere else. It starts at once and goes on while the rest is still being read. If it isn't there or falls silent, the browser's own voice reads. Admins choose one of six speakers for everyone under **Advanced → Reading aloud**, where **Play this voice** lets them hear one before they save it.
- Browsers only allow the microphone over HTTPS or on `localhost`.
- Recordings go to the speech-to-text provider with the table names and business terms that help it spell them. Datalyst doesn't keep them.

Speaking your questions works at once when the AI model is from OpenAI or Groq. Otherwise an admin chooses a provider under **Advanced → Voice**.

## Files

Attach CSV, Excel, Parquet or PDF files in a chat, or use **Data → Add data**. Files added in a chat go to **My uploads**, where they can be combined.

Your uploads are private to you and the admins. An admin can share them with others, but can't take them from you. An admin's uploads are open to everyone until they change it. Uploading a file with the same name later replaces its tables. A file never replaces the tables of another one: if `Budget 2023.xlsx` and `Budget 2024.xlsx` both have a sheet `Data`, the second becomes `budget_2024_data`. Files with the same name attached together are all kept too: the second one gets a table named like `sales_2`.

| File | How it is read |
|---|---|
| CSV (`.csv`, `.tsv`, `.txt`) | One table. Amounts such as `$1,200.50` and `12%` become numbers when their meaning is clear. If one column has decimal commas (`12,50`), then `1.234` in the others is 1234. A note tells you about rows with extra values, and about dates and numbers that could be read two ways. |
| Excel (`.xlsx`, `.xlsm`) | One table per sheet, or one for each table when several lie below each other with an empty row between. Title lines, empty sheets and hidden sheets are skipped. The value of merged cells counts for every row they cover; titles on two lines become one (`c_2025_q1`). A formula is read as the value Excel last saved. Save old `.xls` files as `.xlsx` first. |
| Parquet (`.parquet`, `.parq`, `.pq`) | One table. Lists and nested values become JSON text, and times with a time zone become UTC. |
| SQLite (`.sqlite`, `.sqlite3`, `.db`, `.db3`) | A data source of its own, added on the **Data** page and not in a chat. It is a copy: use **Replace** to update it, and close the program that uses the file first. |
| PDF (`.pdf`) | One table per table in it, after you have checked them (below). |

Damaged files are refused, and so are encrypted ones, except PDFs you have the password for.

### Tables in a PDF

Datalyst finds the tables and shows each one next to its page. Compare the numbers, correct what is wrong, leave out what you don't need, and choose **Add**. Nothing is added before that. The PDF itself is not kept.

- **What it reads:** tables with lines, financial reports without lines, merged cells, sideways pages, and tables that go on over several pages. `(1,234)` becomes -1,234, and a dash becomes an empty value.
- **What it doesn't read:** the text around the tables, so also not numbers inside sentences, and charts. A PDF without tables says so. No program reads every PDF right, which is why you check. Values it is unsure about are listed above the table.
- **Note for the AI model:** the heading, the page, and units such as "₹ in lakhs" are kept with the table. If the unit is missing, type it in, or answers can be off by that factor.
- **Scanned pages**, photos of pages, and tables pasted as pictures are read on your own server. Tilted, sideways and upside-down pages are turned upright, curled pages are flattened, and speckle is removed. It reads Latin letters and Chinese. Check these tables with more care: on a poor scan a `$` or `%` can be read as a digit, and a comma as a dot. A comma that can only be a misread one is put right, and listed above the table. A page can take some seconds, or longer on a small server.
- **Scans read by the AI model:** for scans that are hard to read, an admin can use the AI model instead (**Advanced → Uploads**). The pictures of those pages are then sent to the AI provider, and the model must accept pictures. Numbers that Datalyst's own reading does not find are pointed out. Off by default, and never done for data whose rows may not be sent to the AI model.
- **Limits:** 100 pages at a time, 30 of them scanned. Choose the pages under **Password or pages**.

## Google Sheets

Use **Data → Add data → Google Sheets**, and paste the link from your browser's address bar. For several spreadsheets in one source, put each link on its own line: questions can then combine them.

| The sheet is | What to do |
|---|---|
| Shared by link | In Google Sheets, choose **Share → General access → Anyone with the link**, as Viewer. Whoever has the link can see the sheet. |
| Private | Share it with a Google service account, and give Datalyst its key (below). |

- **Up to date:** Datalyst fetches the sheets every 15 minutes, or at once with **Fetch now**. If Google can't be reached, or the sheet is no longer shared, questions use the last copy, and the **Data** page says why.
- **Tables:** every visible tab with data is a table, named after the tab. A tab still called "Sheet1" gets the name of the spreadsheet. Title lines above the column names are skipped. Keep one table per tab.
- **Read-only:** Datalyst never changes a sheet.
- **Who can use it:** yours are private to you and the admins, like uploads. An admin chooses it while adding them.
- **Limits:** 20 spreadsheets per source, each up to the size limit for uploads (**Advanced → Uploads**). An Excel file that is only opened in Google Sheets needs a service account, or **File → Save as Google Sheets**.

### Private sheets

A service account is a Google login for programs. It sees only what is shared with it.

1. In the [Google Cloud console](https://console.cloud.google.com/), choose or make a project, and turn on the **Google Drive API** (**APIs & Services → Library**).
2. Under **IAM & Admin → Service Accounts**, make a service account. It needs no roles.
3. Open it, and choose **Keys → Add key → JSON**. Your browser downloads the key file.
4. In Google Sheets, choose **Share** and add the service account's e-mail address (it ends in `gserviceaccount.com`) as **Viewer**.
5. In Datalyst, choose **Private** and upload the key file.

The key is stored with the source and never shown again. It is encrypted if [`DATALYST_SECRET_KEY`](settings.md) is set. Some companies don't allow service account keys, or sharing outside the company: ask whoever manages your Google Workspace.

## S3 buckets

An admin can connect a bucket with **Data → Add data → S3 bucket**. It works with Amazon S3 and with storage that speaks the same language, such as Cloudflare R2 and MinIO: choose **Other** and enter its endpoint.

- **Files:** CSV (also as `.csv.gz`), Excel, Parquet and PDF, in the folder you choose and all folders in it. Files and folders that start with `.` or `_` are skipped.
- **Series:** files that differ only in a date or number and have the same columns, such as `orders-2026-01.csv` and `orders-2026-02.csv`, become one table. The column `source_file` says which file a row is from. If every file holds everything again, ask for the newest one only. The files are read alike: if one of them has the date `02/14/2026`, then `02/03/2026` in the others is 3 February too. If no file shows the order, the source's page says how the dates were read.
- **Folders such as `year=2026`** become a column.
- **PDFs** need a person: open the source under **Manage**, choose the PDF and check its tables. When the PDF changes, it has to be checked again.
- **Up to date:** Datalyst looks for new, changed and deleted files every 15 minutes, or at once with **Check for changes**. If the bucket can't be reached, questions use the last copy.
- **Read-only:** Datalyst never changes the bucket.
- **Limits:** 5,000 files per source, each up to the size limit for uploads (**Advanced → Uploads**). The server keeps a copy of the data, so it needs the disk space.

### Sign-in

| Sign-in | When |
|---|---|
| Access key | Everywhere. Make one that can only read this bucket. |
| This server's IAM role | Datalyst runs on AWS with a role, or has AWS settings in its environment. The API and the worker both need it. |
| None | The bucket is public. |

On Amazon, this policy is enough:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {"Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::my-bucket"},
    {"Effect": "Allow", "Action": "s3:GetObject", "Resource": "arn:aws:s3:::my-bucket/*"}
  ]
}
```

The secret key is stored with the source and never shown again. It is encrypted if [`DATALYST_SECRET_KEY`](settings.md) is set.

## For admins

- **Data:** connect databases, choose who can use each one (everyone, or only some [groups](#groups) and people), and limit what the AI model sees (below).
- **Tables:** correct what Datalyst knows. [Describe your data by speaking](#describing-your-data-by-speaking), or open a table to describe it or a column, reject a wrong link or add a missing one, define business terms, and delete saved examples. This also works [through the API](api.md#teach-it-about-your-data). A description can say which rows count for a figure, such as "only paid orders count as revenue". To leave rows out of every answer, say "never count test orders".
- **People:** add, block or remove users, correct names and emails, set passwords, and put people in [groups](#groups). Removing someone deletes their chats, memories and private uploads.
- **AI model:** the model that answers, whether it [puts answers in plain English](#answers-in-plain-english), and an optional one for search by meaning.
- **Activity:** everyone's questions, traces and logs, and under **Changes** who signed in and who changed people, groups, access, sources, settings and access tokens.
- **Advanced:** all other options. Each has a good default.

### Describing your data by speaking

The better Datalyst knows what your data means, the better it answers. An admin can simply tell it:

1. On the **Tables** page, choose the data source and then **Describe by speaking**. Datalyst also offers this right after you add a source.
2. Say what the data is about, what a row is in each table, what columns and codes mean, how tables belong together, and what your business words mean. You can speak in several recordings of up to 5 minutes, in any language your speech model knows, and correct or add to the text by typing.
3. Choose **Suggest descriptions**. The AI model sorts what you said into descriptions of the source, its tables and columns, business terms and links, in English.
4. Check each suggestion next to what is written there now. Correct it, or untick it. What fits no table or column is listed, and never guessed.
5. Choose **Save**. Nothing is saved before that.

Without a [speech model](settings.md) the button says **Describe in your own words**, and you type instead. What you said stays there while you visit other pages, until you save it, sign out or reload the page. Everything can still be written by hand too: open a table, or choose **Edit source description**.

### Groups

A group gives a team, such as the sales department, its data in one go.

1. Under **People → Groups**, choose **Add group**, name it and choose its people.
2. Under **Data**, open a source, choose **Only some people**, and pick the group. You can pick more groups, and single people too.

Someone who joins the group can use all its data at once, and someone who leaves it can't any more, unless another group or their own name still gives it. Admins can use everything without a group. Deleting a group never opens a source to more people.

### What the AI model sees

**With every question**, whatever the policy below:

- the description of the source, and the names, types, keys and descriptions of the relevant tables;
- common values of columns that hold a few fixed ones, such as a status or a country, and the first and last date of date columns;
- values in the data that match words of the question;
- the person's memories, and the chat so far with its queries.

**With every answer**, to put it [in plain English](#answers-in-plain-english): its first rows (up to 30), and what Datalyst calculated from all of them. This only happens for sources with the policy `rows`. To turn it off for all sources, switch off **Answer in plain English** under **AI model → Answers**. Only admins can. You are also asked when you set Datalyst up.

Apart from that, the answer's rows are not sent, except as in the table. (An AI tool connected over MCP does get them.)

**To find the source**, in chats on **Auto**: the question, and the names and descriptions of your sources and some of their tables, and the names of some columns.

**When an admin describes a source in their own words**: those words, the names and types of its tables and columns, and their descriptions and business terms. No values from the data. A recording goes to the speech model.

**In the background**, to describe your tables. Each data source has a policy, under **Privacy** on its page:

| Policy | Sent to describe tables | Sent with follow-up questions | Answers in plain English |
|---|---|---|---|
| `rows` (default) | Names, types, statistics, common values and 5 sample rows | A preview of the last answers: 3 rows each | Yes, unless switched off |
| `stats` | The same without sample rows | Only how many rows there were | No |
| `names` | Names, types, keys, comments, and what a column seems to hold, such as an email. No values | Only how many rows there were | No |

If search by meaning is on, descriptions, common values and the question also go to the embedding provider.

So no policy keeps every value away from the model. If no data may leave your network, use local models for everything: questions, descriptions, search by meaning and voice.
