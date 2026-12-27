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

After a merge, a review that asked for changes files one card in Intake. It asks a person to read the
review and names no finding.

`scripts/private_fix.py` holds the rule.
