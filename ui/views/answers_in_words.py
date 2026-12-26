"""The choice whether answers come with a text in plain English, and what it means for
privacy. It is made in the first setup, and later by an admin on the AI model page."""

NAME = "answers.in_words"
LABEL = "Answer in plain English"
ABOUT = (
    "Each answer starts with a few sentences that say what the data shows, such as "
    "“Sales went up by 12% to 4.2 million”."
)
WHAT_IS_SENT = "The rows of each answer are sent to your AI model to write them."
AT_SETUP = (
    "The rows of each answer are sent to your AI model, which says in a few sentences "
    "what they show. Turn this off if you don't want that. You can change it later."
)
IF_ON = (
    f"{WHAT_IS_SENT} Turn this off if you don't want that. Sources whose **Privacy** "
    "choice keeps rows from the AI model are left out."
)
IF_OFF = (
    "Answers are numbers, tables and charts without a text, and no rows are sent to "
    "write one. The AI model can still see samples of your data: that is set for each "
    "source, under **Privacy**."
)
SENT_FROM_NOW_ON = "Saved. From now on, the rows of answers are sent to your AI model."
NOT_SENT_ANY_MORE = "Saved. No more rows are sent to put answers in words."
