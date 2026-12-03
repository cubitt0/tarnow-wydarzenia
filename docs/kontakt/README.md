# "Kontakt" form: setup

A Google Form where visitors pick a topic, leave their email and write a message. Each response is
emailed to you in full, and pressing **Reply** in Gmail answers the visitor directly.

Takes about 15 minutes. You need a Google account and this folder:

- [`form-header.png`](form-header.png): header image, 1600×400 (source: [`scripts/form-header.html`](../../scripts/form-header.html),
  re-render with `scripts/render_form_header.sh`)

![header](form-header.png)

---

## 1. Create the form

1. Open <https://forms.google.com> → **Blank form**.
2. Title: **Kontakt**
3. Description:
   > Masz pytanie, znalazłeś błąd w wydarzeniu albo znasz źródło, którego brakuje w kalendarzu? Napisz — odpowiemy na podany adres e-mail.

## 2. Add the questions

Add the questions exactly as written below. The email script in step 5 finds the answers by these titles.

| # | Title | Type | Required | Settings |
|---|---|---|---|---|
| 1 | `Temat` | Multiple choice | yes | options below |
| 2 | `E-mail do kontaktu` | Short answer | yes | ⋮ → **Response validation** → *Text* → *Email address*, error text: `Podaj poprawny adres e-mail` |
| 3 | `Wiadomość` | Paragraph | yes | — |

Options for **Temat**:

- Pytanie
- Brakujące wydarzenie
- Błąd w wydarzeniu
- Nowe źródło
- Współpraca / reklama
- Inne

## 3. Settings

**Settings** tab → **Responses**:

- **Collect email addresses**: *Do not collect*. Visitors type their address in question 2, so they don't need a Google sign-in.
- **Limit to 1 response**: off. Turning it on would require visitors to sign in.

**Settings** → **Presentation** → **Confirmation message**:
> Dzięki! Wiadomość dotarła — odpiszemy na podany adres.

## 4. Look: header image and colors

Click the **palette icon** ("Customize theme") at the top of the editor.

| Setting | Value |
|---|---|
| **Header** | *Choose image* → *Upload* → `form-header.png`. Leave the crop as is: the image already has the right 4:1 ratio. |
| **Color** (theme) | **+** (custom) → `#9E3081` |
| **Background** | the lightest of the offered tints. Forms doesn't accept a custom background hex. |
| **Header** text | Roboto, 24 |
| **Question** text | Roboto, 12 |
| **Text** | Roboto, 11 |

The theme color `#9E3081` is the magenta of the "Tarnów" on the site's link preview and of the dot
in the header image. Forms uses it for buttons, the selected radio button and the strip above the form.

### Site palette (for reference)

| Role | Hex |
|---|---|
| Page background | `#FAF8F5` |
| Text | `#1C1B1A` |
| Muted text | `#5D5A56` |
| **Accent: koncerty (form theme)** | **`#9E3081`** |
| Accent: teatr | `#7145B5` |
| Accent: spotkania | `#285CC2` |
| Accent: sport | `#057836` |
| Accent: kino | `#9A4901` |
| Accent: wystawy | `#805C03` |

## 5. Email on every response

### Option A: full message in the email (recommended)

1. In the form editor: **⋮** (top right) → **Apps Script**.
2. Delete the sample code and paste:

   ```js
   // Emails each "Kontakt" response to the form's owner. Reply in Gmail goes to the visitor.
   function onSubmit(e) {
     const a = {};
     e.response.getItemResponses().forEach(r => a[r.getItem().getTitle()] = r.getResponse());
     const topic = a['Temat'] || '—';
     const email = a['E-mail do kontaktu'] || '';
     const msg = a['Wiadomość'] || '';
     const mail = {
       to: Session.getEffectiveUser().getEmail(),
       subject: `[Kontakt] ${topic}`,
       body: `Temat: ${topic}\nE-mail: ${email}\n\n${msg}\n\n— wysłano ${e.response.getTimestamp().toLocaleString('pl-PL')}`,
     };
     if (email) mail.replyTo = email;
     MailApp.sendEmail(mail);
   }
   ```

3. **Save** (disk icon). Name the project `Kontakt – powiadomienia`.
4. Left sidebar → **⏰ Triggers** → **+ Add Trigger**:
   - function: `onSubmit`
   - event source: **From form**
   - event type: **On form submit**
   - failure notification: **Notify me immediately**
5. **Save** → choose your account → *Google hasn't verified this app* → **Advanced** →
   **Go to Kontakt – powiadomienia (unsafe)** → **Allow**. The warning appears because the script
   is your own and unpublished. It's safe to allow.
6. Test: open the form's preview (eye icon) and send a message. Within a minute you should get an
   email titled `[Kontakt] <topic>`. Press **Reply** and check that it's addressed to the email you typed.

The script sends to the account that owns it. To send to a different address, replace
`Session.getEffectiveUser().getEmail()` with `'adres@example.com'`. Gmail allows about 100 such
emails a day, far more than a contact form needs.

Optional: a Gmail filter on `subject:[Kontakt]` → label "Kontakt", never send to spam.

### Option B: notification only (no script)

**Responses** tab → **⋮** → **Get email notifications for new responses**. You only get
"new response" with a link and have to open the form to read it. You can't reply from the email.

## 6. Link it from the site

Done: <https://forms.gle/WqNTic7Jr65s3XFE8> is the "Kontakt" link in the footer of the calendar
(`src/tarnow_events/web/kalendarz.html`), the sources page (`site.py`), the event pages (`seo.py`) and in
the main README. If the form is ever replaced, change it in those four places.

Responses are kept in the form (**Responses** tab). Unlike the Facebook form, this one doesn't need
a linked Sheet or a published CSV: the build never reads it.
