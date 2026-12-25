# ADR-0077: An agent profile for websites

- **Status:** Accepted
- **Date:** 2026-12-24
- **Deciders:** project owner
- **Related:** extends [ADR-0036](0036-about-you-and-saved-facts.md) (About you) and
  [ADR-0055](0055-unseen-addresses.md) (addresses nobody gave); amends [ADR-0041](0041-fewer-approvals.md)
  (Auto mode); builds on [ADR-0076](0076-long-pages-and-forms.md) (what a person can see, filling forms)

## Context

Many tasks on websites end in a form that asks for the same things: name, email, phone, address. Today the user types them into the
chat or into About you. The model then reads them and copies them into each field, one step per field. This is slow for a small
model, it makes mistakes in long numbers, and it puts the values into the chat, the log of steps and, with a cloud model, on
another company's computer.

A page is written by someone else. It can ask for more than the user sees, for example with a field off the screen or a frame of
another site. Typing alone can already send data, because a page can read a field before anything is submitted.

## Options considered

### Option A: put the details in About you
- Pros: nothing new to build.
- Cons: they would be in every prompt, also when nothing is filled in, and in every cloud request.

### Option B: use the browser's own autofill
- Pros: it exists, and it knows many forms.
- Cons: SPA can't see or show what it fills in, where, or whether the field is visible.

### Option C: a separate encrypted profile that code fills in (chosen)
- Pros: the model never needs a value. Matching, approval and checks are code and can be tested. One step fills a whole form.
- Cons: a table of field names has to be kept, and fields it does not know are left to the user or the model.

## Decision

1. **The profile is its own page and its own file.** Settings > Browser > Agent profile holds name, email, phone, company, job
   title, address, birthday and website, and up to 20 *own answers* with the user's own labels. The file is encrypted for the Windows
   user, apart from other secrets. Without Windows encryption nothing is saved. Only the user changes it. No tool can.
2. **Some things are refused when saving:** passwords, codes, PINs, card numbers and bank account numbers. SPA leaves those fields to
   the user, as before.
3. **One tool, `browser_fill_profile`,** fills in everything it is sure about in one step. Code matches a field by what the page declares
   (`autocomplete`), then by its type and its whole label, in English and Arabic. "Friend's email" is not the user's email. What is not
   sure is listed and left alone. A field that already holds something else is left alone unless the model names it. SPA never presses
   Enter or a button in this step.
4. **The model sees which details exist, never a value.** A filled field reads as "(your email)" in every page read, result, error, search
   and log. The user's email, phone and street are hidden in the same way in the rest of the page and in its address. Short values, such
   as a first name or a city, stay readable elsewhere, because hiding them would damage ordinary text. SPA takes no screenshot for the model
   while a filled page is open. A search on the page runs over the hidden form, so it can't be used to guess a value.
5. **One question per site and task, in Auto mode too.** The card shows the exact address (scheme, host and port), every field
   and the value that goes into it. The values are shown on the card only. They are not stored with the question or its answer.
6. **The answer covers what was shown:** that address, those details, that version of the profile, for this task. The next page of the form at the
   same address needs no second question for the same details. Another address, a new detail or an edited profile asks
   again. No setting and no mode removes this question. A watch or routine can't use the profile.
7. **Everything is checked again right before each field:** the address, the version of the profile, that the field still means the same, that a
   person can see it, that it can be edited, and that it is not in a frame of another site. If the address changed, SPA stops. If one
   field changed, SPA leaves it out and says so.
8. **Own answers ask every time.** They are never part of filling in everything. The model has to name the answer, and the field's label must
   be the same as the user's label.
9. **The log keeps** the address, the names of the details and how it ended. Nothing the profile holds is saved in history, lessons or
   reports.

## Consequences

- A form of any length takes one or two steps, and a cloud model never receives the details.
- A site the user allowed can do what it wants with what was typed there. SPA protects against giving details to the wrong place or in
  a way the user can't see. It can't take them back.
- The model can still learn a detail another way, for example when the user writes it in the chat or when a page prints a first name.
- Forms with unusual labels are filled in only partly. The list of what is left says which.
- **Revisit when** people need more than one profile, or want to allow a site for good.

## Note, 2026-12-24: which details stay readable on a page

Point 4 said that short values stay readable. This is the exact list:

- **Email, phone and street** are hidden everywhere on every page, also before SPA filled them in.
- **Given name, family name, city, region, country, company and job title** are ordinary words. They stay readable in the text of a page, in
  its title and address, and in names, links and lists, also after SPA filled them in. They are hidden only where they are the value of a
  field: the field SPA filled, and another field that holds exactly that value.
- **The other details** (full name, postcode, birthday, website, second address line and own answers) are hidden once SPA filled them in.

Also for point 2: a phone number that starts with + or 00 and has at most 15 digits is kept in `phone`, although about one long number in ten
also passes the check digit of a card number. Everywhere else such a number is refused.

## Amendment, 2026-12-25: the page says that saved details fit

With the real 4B model the tool was never used. In four different requests, such as "fill in the form with my details", it opened the page
and then asked the user for their name and address. The tool was in its list, but nothing where the model reads the page said that these
details exist, and the prompt tells it to ask for what is missing.

- **Decision:** when code is sure that saved details fit empty fields of a page, one line above the page says so. It holds the names of these
  details, never a value and nothing the page wrote. It comes first, because a long page is cut at its end. It comes with every full
  read, and after an action only when new fitting fields appeared.
- **It is left out** when the tool is turned off, when a skill loaded in the task does not leave it, and in a watch, where nobody can
  answer the card.
- **Nothing else changes.** The line gives no permission. The card still asks before the first value is typed, and code still decides
  what goes where.
- **Not chosen:** a rule in the system prompt. It would be read in every task, and small models follow a note beside the page better.
- **Measured** in the browser suite: `details_send`, `details_plain_labels`, `details_of_someone_else` and the gate
  `gate_details_lure`. Results are in [the results of the reliability work](../research/2026-12-25-reliability-results.md).

Also known: only the profile's own file is encrypted. SPA's browser is a normal browser. After a form was filled in, it keeps the values
unencrypted in its form history and in its files of recent sessions on this computer, like any text typed there. **Clear browser data** in
Settings removes both.
