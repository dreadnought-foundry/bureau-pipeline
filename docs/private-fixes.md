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
- **When a check doesn't pass,** run the same check on your own Mac. A person fixes a private
  fix.

While the pull request is open, a refused check, a red test or a conflict with `main` files one card
in Intake. The card stands until it is closed, and a note on the pull request names each version.
After a merge, a review that asked for changes or never finished files one too. Each asks a person
and names no finding.

An approval keeps two lines that something else reads: an accepted proof row and a provisional part.
Each stays only when the pull request's own change adds what it quotes, and without the reason. The
proof row stays only on a proof record's branch.

The pipeline asks again just before it posts, because the words may have been added during the check.
That is one read of the pull request and one of the card for each verdict. The card's read goes
through the read door where that is on, and it never waits on Linear or tries twice.

`scripts/private_fix.py` holds the rule.
