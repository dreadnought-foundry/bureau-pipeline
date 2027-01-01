# Private fixes

A private fix says on GitHub only "Security fix, details in chat". The reviewer, the tester and the
merge gate work as they do for any pull request. Their comments give the verdict, one fixed sentence
and a link to the run. What they found is on the card, in a comment that opens `🔒 private-finding:`.

In a project without customers, the verdict also keeps `serious:no` when the reviewer wrote it, so the
merge step goes on as it does for any change (DRE-13702). The word goes, and the merge step waits, when
the card the branch names doesn't exist.

## What you do

- **Give the card the label `private-fix` when you file it.** It counts like the words.
- **Put the words in the title, the text or the card before you open the pull request.** The pipeline
  asks once, when a check starts.
- **Put the words in the pull request's own title whenever it carries several cards.**
- **Write the reason only in a comment on the card, never in its description.** In a private
  repository, Linear copies the description into the pull request.
- **Name a card that exists in the branch.** When the card doesn't exist, the comment says so.
- **When a check doesn't pass,** read the reason on the card in Linear. A person fixes a private
  fix, and doesn't repeat the reason on GitHub.
- **Name a card.** A finding that can't be written on a card leaves no verdict. The check goes red,
  and nothing merges until the check has run again.
- **When the card can't be read,** any pull request gets no verdict and a red check, because nobody can
  tell whether it is a private fix. The pipeline tries for about two minutes first, and the sweep
  starts the review again once.

While the pull request is open, a refused check, a red test or a conflict with `main` files one card
in Intake. The card stands until it is closed, and a note on the pull request names each version.
After a merge, a review that asked for changes or never finished files one too. Each asks a person
and names no finding.

An approval keeps two lines that something else reads: an accepted proof row and a provisional part.
Each stays only when the pull request's own change adds what it quotes, and without the reason. The
proof row stays only on a proof record's branch.

A third line, `files-not-read: none`, stays on an approval and on a request for changes too. It says
only that the reviewer read every file, and it names no finding and no number: with any other value
the line is left out. The merge step reads it where a project lets every change wait for its review.

The pipeline doesn't read such a comment, so it can't repeat one.

The pipeline asks again just before it posts, because the words may have been added during the check.
That is one read of the pull request and one of the card for each verdict, and more only while a read
fails. The card's read goes through the read door where that is on.

`scripts/private_fix.py` holds the rule.
