"""How to get a watch history out of each streaming service: the text of the app's guide pages.

GUIDES[code] is one service's page:
  summary   one or two sentences: the route and how long it takes
  link      the page where the export starts
  file      what to upload
  methods   the ways to export, best first. Each: name, time, checked (how far these steps
            have been confirmed, shown as a label), ok (True only when the steps were run for
            this household's own history), intro, steps, get (what you end up holding).
            A step is {"do": the action, "more": the detail, "link": {"label", "url"},
            "script": a path under web/ whose text the page shows with a copy button}.
  trouble   [problem, what to do] pairs

Words between `backticks` are keys to press or text to type. Menu and button names are the
services' own wording as of December 2026, taken from their help pages and from the public
text of their request forms; nothing here was run while signed in except the Prime Video
console export. Where a service does not say what its file contains, the page says so.
"""

LIST = {
    "name": "A list you type yourself",
    "time": "As long as it takes to type",
    "checked": "Works today",
    "ok": False,
    "intro": "For when the service's own file never arrives or has no watch history in it.",
    "steps": [
        {"do": "Make a plain text file with one title per line.",
         "more": "TextEdit works: choose Format > Make Plain Text, then save it with a name ending in .txt. "
                 "Write titles the way the service shows them, for example Cold Harbor or Sandglass: Part Two."},
        {"do": "Put the day first if you know it.",
         "more": "A line can start with the day as year-month-day, then a comma, then the title: 2026-03-14, Quillon. "
                 "A line with no day is filed under the day you upload it."},
        {"do": "Upload the file with the button on this page.",
         "more": "Titles that match the catalog turn grey in the picks; the rest are listed as not recognised."},
    ],
    "get": "A .txt file. Uploading it again later adds only the lines that are new.",
}

GUIDES = {
    "amp": {
        "summary": "Prime Video has no export button. The fast way is a short script run on Prime's own watch-history page, "
                   "about two minutes. Amazon's official data request also works and takes up to a day.",
        "link": "https://www.primevideo.com/settings/watch-history",
        "file": "watch-history-export.csv, or the ZIP from Amazon's data request",
        "methods": [
            {
                "name": "Run the export script on the watch-history page",
                "time": "About 2 minutes",
                "checked": "How the history on file was exported",
                "ok": True,
                "intro": "The page only loads a screenful at a time. The script scrolls it to the end for you, collects every "
                         "play as it loads, and saves them as one file. It runs in your own browser and sends nothing anywhere.",
                "steps": [
                    {"do": "Open the watch-history page in Chrome on a computer, signed in to Amazon.",
                     "more": "It is the same page at primevideo.com/settings/watch-history and amazon.com/gp/video/settings/watch-history. "
                             "From Prime Video's own menus: your profile name, then Account & Settings, then the Watch history tab. "
                             "The page shows the profile you are using, so switch profile first if you want another one.",
                     "link": {"label": "Open the watch-history page", "url": "https://www.primevideo.com/settings/watch-history"}},
                    {"do": "Reload the page with `Cmd+R`, then leave it alone. Do not scroll.",
                     "more": "The script can only catch plays that load after it starts. Anything you scroll past first is missed."},
                    {"do": "Open the console with `Cmd+Option+J`.",
                     "more": "On Windows it is `Ctrl+Shift+J`. A panel opens beside or under the page with a blinking cursor at the bottom."},
                    {"do": "Copy the script, click in the console, paste with `Cmd+V` and press `Enter`.",
                     "more": "If Chrome refuses the paste, type `allow pasting`, press `Enter`, then paste and press `Enter` again. "
                             "Chrome asks that once because pasting code you have not read is risky; the whole script is shown here.",
                     "script": "export/prime-watch-history.js"},
                    {"do": "Wait while the page scrolls itself to the bottom.",
                     "more": "Keep the tab in front. A long history takes a minute or two. When it reaches the end the console prints "
                             "Exported and the number of rows, and a file named watch-history-export.csv downloads. "
                             "Allow the download if Chrome asks."},
                    {"do": "Upload watch-history-export.csv with the button on this page.",
                     "more": "Plays already on file are skipped, so exporting the whole history again each time is fine."},
                ],
                "get": "watch-history-export.csv: one row per play with the day, Series or Movie, the title and the episode. "
                       "Days are in UTC, so a late-evening play can be dated the next day.",
            },
            {
                "name": "Ask Amazon for your data",
                "time": "Minutes to a day",
                "checked": "Steps from Amazon's help page; not run here",
                "ok": False,
                "intro": "The official route. Slower, but it needs no script.",
                "steps": [
                    {"do": "Open Amazon's Request Your Data page and sign in.",
                     "more": "From the menus: Account & Lists, then Account, then Data and privacy, then Request your data.",
                     "link": {"label": "Open Request Your Data", "url": "https://www.amazon.com/hz/privacy-central/data-requests/preview.html"}},
                    {"do": "In the list of data categories choose Prime Video, then click Submit Request.",
                     "more": "Do not choose Request All Your Data: that is a very large download and a much longer wait."},
                    {"do": "Open the email Amazon sends and click the confirmation link.",
                     "more": "The request does not start until you do. Check spam if nothing arrives within a few minutes."},
                    {"do": "Wait for a second email saying the data is ready, and download the ZIP from its link.",
                     "more": "People report the Prime Video category arriving within minutes to a day. Amazon allows itself up to a month."},
                    {"do": "Upload the ZIP as it is.",
                     "more": "The history is the file PrimeVideo.ViewingHistory.csv inside it; uploading that file alone works too."},
                ],
                "get": "A ZIP with PrimeVideo.ViewingHistory.csv inside. Some exports name the file differently; if the upload "
                       "is refused, open the ZIP and upload the file with ViewingHistory in its name.",
            },
        ],
        "trouble": [
            ["The script exports 0 rows, or far fewer than you expect",
             "Reload the page, do not touch it, and run the script again. Scrolling before it starts is the usual cause."],
            ["Chrome will not paste into the console", "Type `allow pasting`, press `Enter`, then paste again."],
            ["The page shows a sign-in screen", "Sign in, go back to the watch-history page, then reload before running the script."],
            ["It is someone else's history", "The page follows the profile in use. Switch profile on Prime Video, reload, and export again."],
            ["Nothing downloads", "Look for a blocked-download icon at the right of Chrome's address bar and allow it, then run the script again."],
        ],
    },
    "nfx": {
        "summary": "Netflix lets you download each profile's history from its website in under a minute. "
                   "It has to be a web browser: the phone and TV apps do not have the button.",
        "link": "https://www.netflix.com/viewingactivity",
        "file": "NetflixViewingHistory.csv, one per profile",
        "methods": [
            {
                "name": "Download each profile's history",
                "time": "Under a minute a profile",
                "checked": "Steps from Netflix's help page; not run here",
                "ok": False,
                "steps": [
                    {"do": "Open netflix.com/account in a web browser on a computer and sign in.",
                     "more": "A phone's browser works too. The Netflix apps do not.",
                     "link": {"label": "Open the Netflix account page", "url": "https://www.netflix.com/account"}},
                    {"do": "Click Profiles, then the profile whose history you want.",
                     "more": "Every profile keeps its own history. Start with the one you watch on most."},
                    {"do": "Open Watch history.",
                     "more": "Netflix renamed this: older screens call it Viewing activity. "
                             "The shortcut netflix.com/viewingactivity opens it for the profile you are using right now."},
                    {"do": "Scroll to the bottom of the list and click Download All.",
                     "more": "If you cannot see it, click Show More until the list ends. "
                             "A file named NetflixViewingHistory.csv saves to your Downloads folder."},
                    {"do": "Upload NetflixViewingHistory.csv with the button on this page.",
                     "more": "Then go back and repeat for each other profile. Every download has the same name; that is fine, "
                             "upload them one after another."},
                ],
                "get": "NetflixViewingHistory.csv: a title and a date per row. Titles you hid from your history are not in it.",
            },
            {
                "name": "Ask Netflix for all your data",
                "time": "Up to 30 days",
                "checked": "Steps from Netflix's help page; not run here",
                "ok": False,
                "intro": "Only worth it for a closed account, or if you want every profile in one file.",
                "steps": [
                    {"do": "Open netflix.com/account/getmyinfo, signed in as the account owner, and submit the request.",
                     "more": "Netflix emails a confirmation link first; the request starts when you click it.",
                     "link": {"label": "Open the data request page", "url": "https://www.netflix.com/account/getmyinfo"}},
                    {"do": "Wait for the email saying your information is ready, and download the ZIP.",
                     "more": "Netflix says this can take up to 30 days."},
                    {"do": "Upload the ZIP as it is.",
                     "more": "The history is ViewingActivity.csv in the CONTENT_INTERACTION folder, with every profile in one file."},
                ],
                "get": "A ZIP. Its ViewingActivity.csv has a row for every play on every profile.",
            },
        ],
        "trouble": [
            ["There is no Download All button", "You are in an app. Open netflix.com in a web browser instead."],
            ["Only one person's shows came through", "Each profile downloads separately. Repeat the steps for the others."],
            ["Something you watched is missing", "Titles hidden from the watch history are left out of the download, and there is no way to get them back."],
            ["You cannot find Viewing activity", "It is now called Watch history, under Profiles on the account page."],
        ],
    },
    "hlu": {
        "summary": "Hulu has no download button. You ask for a report of your personal information; "
                   "it arrives as a PDF, usually within a day or so, and the watch history is a table inside it.",
        "link": "https://secure.hulu.com/account/privacy",
        "file": "The report PDF from Hulu",
        "methods": [
            {
                "name": "Request your report from Hulu",
                "time": "About a day, by Hulu's own figures",
                "checked": "Labels from Hulu's privacy page and user write-ups; not run here",
                "ok": False,
                "steps": [
                    {"do": "Sign in at hulu.com in a web browser on a computer.",
                     "more": "If your Hulu now lives inside the Disney+ app, try this page first; if Hulu sends you to Disney, use the Disney+ guide instead.",
                     "link": {"label": "Open Hulu's privacy page", "url": "https://secure.hulu.com/account/privacy"}},
                    {"do": "Go to Account, then Privacy and Settings, then US State Privacy Rights.",
                     "more": "Older accounts show this as California Privacy Rights. The button above goes straight there."},
                    {"do": "Under Right to Know, click Request report.",
                     "more": "If Hulu offers a choice, pick the specific pieces of your information, not the categories: "
                             "only the first contains what you watched."},
                    {"do": "Confirm it is you when Hulu asks.",
                     "more": "Hulu checks with your account sign-in and may also email you. About a third of requests were turned down "
                             "last year for failing this check, so answer any email it sends."},
                    {"do": "Download the PDF when Hulu says it is ready.",
                     "more": "Watch both your email and the same privacy page: write-ups disagree about where the link appears."},
                    {"do": "Upload the PDF as it is with the button on this page.",
                     "more": "It also holds billing details. Only the watch-history table is read; the upload stays on this computer."},
                ],
                "get": "A PDF report. Whether it reaches back further than the last twelve months is not documented.",
            },
        ],
        "trouble": [
            ["The upload says there is no watch history in the file", "The PDF reader here has not been tried on a real Hulu report yet. "
             "Keep the file and say so; the upload is saved in data/history/raw either way."],
            ["Hulu turned the request down", "It could not confirm who you are. Request again while signed in, and answer the email. Or call 855-738-6978."],
            ["You cannot find the privacy page", "Use the button above while signed in on a computer; the page is not in the apps."],
        ],
    },
    "dnp": {
        "summary": "Disney+ has no download button. You fill in Disney's privacy request form; "
                   "the reply takes about nine days on average and comes as a PDF with a Titles Watched table.",
        "link": "https://usprivacy.disney.com",
        "file": "The report PDF from Disney",
        "methods": [
            {
                "name": "Send Disney a privacy request",
                "time": "About 9 days, by Disney's own figures",
                "checked": "Form labels checked on the live form; not submitted here",
                "ok": False,
                "steps": [
                    {"do": "Open Disney's privacy request form.",
                     "more": "It is titled The Walt Disney Company Privacy Request Form. It is for US residents; other countries are sent to a different form.",
                     "link": {"label": "Open the request form", "url": "https://usprivacy.disney.com"}},
                    {"do": "For I am a (an), choose Customer."},
                    {"do": "For Select request type, choose Request my personal information.",
                     "more": "Not the option about personal information collection, use, and sharing: that one only sends a list of categories."},
                    {"do": "Under the question about which members of the Walt Disney family the request relates to, tick Disney Streaming Services.",
                     "more": "Its full label is Disney Streaming Services (e.g. Disney+ and ESPN+). Ticking All members also works."},
                    {"do": "Fill in your name, the email address of your Disney account (twice), Country or Region and State, then click Submit.",
                     "more": "It must be the email you sign in to Disney+ with, or Disney cannot find the account."},
                    {"do": "Click the link in the email Disney sends to verify your address.",
                     "more": "Nothing happens until you do. Disney may also write back asking for more proof of who you are."},
                    {"do": "When the report arrives, upload the PDF as it is with the button on this page.",
                     "more": "How Disney delivers it is not documented; follow the instructions in its email."},
                ],
                "get": "A PDF, named with your request number and ending in _Final.pdf, with a Titles Watched table.",
            },
        ],
        "trouble": [
            ["You got a list of categories, not your history", "The request type was the collection-and-sharing one. Send a new request and choose Request my personal information."],
            ["Nothing has arrived", "Look for the verification email, including in spam. The request waits for that click."],
            ["The upload says there is no watch history in the file", "The PDF reader here has not been tried on a real Disney report yet. "
             "The upload is saved in data/history/raw; say so and it can be fixed against your file."],
        ],
    },
    "mxx": {
        "summary": "HBO Max keeps no watch-history page, only Continue Watching. The one route is Warner Bros. Discovery's "
                   "data request, which can take 45 days or more, and nobody documents whether the report lists what you watched.",
        "link": "https://www.wbdprivacy.com/access-data-request/",
        "file": "Whatever Warner Bros. Discovery sends, or a list you type",
        "methods": [
            {
                "name": "Ask Warner Bros. Discovery for your data",
                "time": "Typically within 45 days",
                "checked": "Form checked on the live page; what arrives is undocumented",
                "ok": False,
                "steps": [
                    {"do": "Open the Access Your Data page.",
                     "link": {"label": "Open Access Your Data", "url": "https://www.wbdprivacy.com/access-data-request/"}},
                    {"do": "For I am making this request on behalf of, choose myself."},
                    {"do": "Enter your first name, last name and the email address of your HBO Max account."},
                    {"do": "For the question about using a mobile number to create an account, choose No.",
                     "more": "That question is for other Warner apps. Choose Yes only if you signed up to HBO Max with a phone number."},
                    {"do": "Choose United States, then your state.",
                     "more": "Only states with a privacy law are listed, about twenty of them. If yours is missing, this form cannot be used; "
                             "call 1-866-324-3637 or use the typed list below."},
                    {"do": "Click Submit, then click the link in the email that follows to verify your address."},
                    {"do": "When the report arrives, upload it as it is.",
                     "more": "A CSV, a JSON file or a ZIP of them can be read if it has a title and a date in it. If it is refused, it has no "
                             "watch history this reader recognises."},
                ],
                "get": "A report, format unknown. One person who wrote about trying this never got a reply.",
            },
            LIST,
        ],
        "trouble": [
            ["Your state is not in the list", "The form only serves states with a privacy law. Phone 1-866-324-3637, or type a list."],
            ["The file has no watch history", "That is possible: Warner does not say what the report contains. Use the typed list."],
            ["Can the app's own list be copied?", "Only Continue Watching, under My Stuff, and titles drop off it after 90 days."],
        ],
    },
    "atp": {
        "summary": "Apple keeps your Apple TV app play history and will send a copy on request. "
                   "It takes up to about a week, and the download link then lasts 14 days.",
        "link": "https://privacy.apple.com",
        "file": "The Apple Media Services ZIP",
        "methods": [
            {
                "name": "Request a copy of your data from Apple",
                "time": "Up to about a week",
                "checked": "Steps from Apple's support page; not run here",
                "ok": False,
                "steps": [
                    {"do": "Open privacy.apple.com and sign in with your Apple Account.",
                     "more": "Use the account the Apple TV app is signed in to. Apple will ask for your two-factor code.",
                     "link": {"label": "Open privacy.apple.com", "url": "https://privacy.apple.com"}},
                    {"do": "Under Get a copy of your data, click Request a copy of your data."},
                    {"do": "Tick Apple Media Services information and nothing else, then click Continue.",
                     "more": "That one box covers the TV app, along with Music and the App Store. Ticking more only makes the wait longer."},
                    {"do": "Leave the maximum file size as it is and click Complete request."},
                    {"do": "Wait for Apple's email saying your data is ready, then download it from privacy.apple.com.",
                     "more": "You have 14 days from that email. If the download comes in several parts, get all of them."},
                    {"do": "Upload the ZIP as it is with the button on this page.",
                     "more": "If it came in parts, upload the part that holds the file Video Play Activity.csv. "
                             "Apple Music Play Activity.csv is the music history and is not what is wanted."},
                ],
                "get": "A ZIP. The TV history is the file Video Play Activity.csv; Apple does not publish its columns, "
                       "so this reader looks for a title and a date and has not been tried on a real one.",
            },
            LIST,
        ],
        "trouble": [
            ["The link has expired", "It lasts 14 days. Make the request again."],
            ["The upload is refused", "Open the ZIP, find Video Play Activity.csv, and upload that file on its own."],
            ["The history looks empty", "Clear Play History on a device erases it at Apple too. Only plays since then are kept."],
        ],
    },
    "pmp": {
        "summary": "Paramount+ has no watch-history page, only Keep Watching. The one route is Paramount's privacy request form; "
                   "it gives no time and does not say what the reply contains.",
        "link": "https://privacy.paramount.com/consumer",
        "file": "Whatever Paramount sends, or a list you type",
        "methods": [
            {
                "name": "Send Paramount a privacy request",
                "time": "Not stated; allow some weeks",
                "checked": "Form labels checked on the live form; what arrives is undocumented",
                "ok": False,
                "steps": [
                    {"do": "Open Paramount's privacy request form.",
                     "link": {"label": "Open the request form", "url": "https://privacy.paramount.com/consumer"}},
                    {"do": "For I am a (an), choose Consumer."},
                    {"do": "For the type of request, choose Access. Pick only that one.",
                     "more": "Older versions of the form call it CCPA Right to know. The form rejects more than one type."},
                    {"do": "Enter your first name, last name, email, Country of residence and State.",
                     "more": "Use the email of your Paramount+ account."},
                    {"do": "Under Select Brand(s) for your request, choose Paramount +.",
                     "more": "It is written with a space. The list is long and also has CBS All Access, Showtime and Pluto TV; All brands works too."},
                    {"do": "Tick the Confirmation box and submit. Answer the email if Paramount writes to verify who you are."},
                    {"do": "When the reply arrives, upload its file as it is.",
                     "more": "A CSV, a JSON file or a ZIP of them can be read if it has a title and a date in it."},
                ],
                "get": "A reply by email, format unknown. No one has published what a Paramount+ report contains.",
            },
            LIST,
        ],
        "trouble": [
            ["The form will not submit", "Check that only one request type is selected."],
            ["The file has no watch history", "That is possible: Paramount does not say what it sends. Use the typed list."],
            ["No reply", "Phone (888) 841-3343 and quote the email address you used."],
        ],
    },
    "pct": {
        "summary": "Peacock has no watch-history page, only Continue Watching. The one route is NBCUniversal's "
                   "rights request form; it gives no time and does not say what the reply contains.",
        "link": "https://privacyportal.onetrust.com/webform/17e5cb00-ad90-47f5-a58d-77597d9d2c16/2aa79e13-e7d2-4d45-b928-7df9a72bec32",
        "file": "Whatever NBCUniversal sends, or a list you type",
        "methods": [
            {
                "name": "Send NBCUniversal a rights request",
                "time": "Not stated; allow some weeks",
                "checked": "Form labels checked on the live form; what arrives is undocumented",
                "ok": False,
                "steps": [
                    {"do": "Open the Individual Rights Request Portal.",
                     "more": "It is linked from Peacock's privacy policy, in the part headed How to Make a Request. It serves residents of states with a privacy law.",
                     "link": {"label": "Open the request portal",
                              "url": "https://privacyportal.onetrust.com/webform/17e5cb00-ad90-47f5-a58d-77597d9d2c16/2aa79e13-e7d2-4d45-b928-7df9a72bec32"}},
                    {"do": "For I am a, choose Consumer."},
                    {"do": "For I am making this request to, choose Access Information."},
                    {"do": "For Access request option(s), choose Specific pieces of Personal Information collected about me.",
                     "more": "The other option, Categories, only sends a list of the kinds of data kept."},
                    {"do": "For Select applicable brand(s), choose Peacock. Answer No to including additional brands."},
                    {"do": "Enter your first name, last name, the email of your Peacock account, United States and your state, then submit."},
                    {"do": "Answer the email NBCUniversal sends to confirm it is you.",
                     "more": "It may also ask for your Peacock user ID."},
                    {"do": "When the reply arrives, upload its file as it is.",
                     "more": "A CSV, a JSON file or a ZIP of them can be read if it has a title and a date in it."},
                ],
                "get": "A reply by email, format unknown. No one has published what a Peacock report contains.",
            },
            LIST,
        ],
        "trouble": [
            ["You got a list of categories", "Send a new request and choose Specific pieces of Personal Information."],
            ["The file has no watch history", "That is possible: NBCUniversal does not say what it sends. Use the typed list."],
            ["Your state is not served", "California, Colorado, Louisiana and Oklahoma residents can phone 1-800-447-0663. Otherwise type a list."],
        ],
    },
}
