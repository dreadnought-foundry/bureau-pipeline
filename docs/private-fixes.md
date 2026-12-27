# Private fixes

A private fix says on GitHub only "Security fix, details in chat". The reviewer, the tester and the
merge gate work as they do for any pull request. Their comments give the verdict, one fixed sentence
and a link to the run.

## What you do

- **Put the words in the title, the text or the card before you open the pull request.** The pipeline
  asks once, when a check starts.
- **Put the words in the pull request's own title whenever it carries several cards.**
- **Name a card that exists in the branch.** When the card can't be read, the findings aren't shown,
  and the review runs once more by itself. When the card doesn't exist, the comment says so.
- **When a check doesn't pass,** run the same check on your own Mac. No agent fixes a private fix.

A review that asks for changes files one card in Intake, for a person. Before the merge it asks for the
fix, and after it for somebody to read the review. It names no finding. A failed tester's check files
no card, so look at the pull request.

`scripts/private_fix.py` holds the rule.
