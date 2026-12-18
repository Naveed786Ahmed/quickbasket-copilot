# Spec: Store tools and privacy

- Feature: 01 Store tools and privacy
- Status: Draft
<!-- Draft = being written. Checked = you checked it against the brief. Done = merged. -->

> A spec says WHAT and WHY. Do not write code, file names or libraries here.

## 1. Goal
Customers and support staff need answerable order facts, safe product search, and consistent refund and ticket handling. This feature provides the plain-Python foundation that returns accurate store data, hides private details, and enforces money and ticket rules before any AI is involved.

## 2. User stories
- As a customer, I want to give a loosely typed order number, so that support can still find my order.
- As a customer, I want my phone number and other personal details hidden, so that my private data is not exposed.
- As a support agent, I want product search by name or SKU, so that I can answer product questions quickly.
- As a support agent, I want refund eligibility and amounts calculated by fixed rules, so that refunds are consistent and correct.
- As a support agent, I want controlled ticket creation, so that issues are routed with the right category and priority.

## 3. Rules
- R1: Accept order numbers in common customer formats and normalize them to the form QB-1001. Reject anything that is not an order number.
- R2: An order lookup returns the order number, customer name, masked phone, area, masked delivery note, status, placement date, delivery date, item details, delivery fee, and total. An unknown order returns no order details.
- R3: A full phone number is never shown. Display only the first four digits and the last two digits, with the middle digits replaced by asterisks.
- R4: Delivery notes are customer-written data. Hide any personal data in a note before the note is shown to anyone.
- R5: Personal data is masked with [PHONE], [CNIC], [EMAIL], or [CARD]. Phone numbers may be Pakistani mobile numbers with or without separators and with or without a country code. CNICs, emails, and 16-digit card numbers are also masked. All other words, order numbers, and prices stay exactly the same.
- R6: Product search matches part of a product name or part of a SKU, ignoring letter case. It returns at most five products with price and stock status. An empty search returns nothing.
- R7: Only orders with status delivered are eligible for a refund.
- R8: The SKU being refunded must be one of the item lines on that order. SKU comparison ignores letter case.
- R9: Refund reasons are damaged, wrong_item, missing, expired, not_working, and changed_mind. Letter case, spaces, and dashes are accepted in place of underscores. Any other reason is refused.
- R10: A refund reason is valid only for the item category. damaged, wrong_item, and missing are valid for fresh, grocery, household, and electronics. expired is valid for fresh and grocery only. not_working is valid for electronics only. changed_mind is valid for grocery and household only.
- R11: Refund time is counted from the delivery date, with the delivery date as day 0. Fresh items must be checked by day 1. Grocery, household, and electronics items must be checked by day 7. Day 7 is allowed; day 8 is too late.
- R12: The refund amount is the quantity of the item line multiplied by its price. The delivery fee is never part of a refund.
- R13: Each item line can be refunded once only.
- R14: Issuing a refund checks every refund rule again, regardless of any earlier answer. Refund numbers are sequential from RF-0001. A refused attempt does not consume a refund number.
- R15: A ticket has a summary of 1 to 200 characters, a category, a priority, and an optional order number. If an order number is supplied, that order must exist.
- R16: Ticket categories are order_status, refund, delivery_problem, product_question, complaint, and other. Ticket priorities are low, normal, high, and urgent.
- R17: Ticket numbers are sequential from T-0001.
- R18: Each store has its own tickets and refunds. Every new store starts with none.

## 4. Acceptance criteria
- R1-a: Given a customer types qb1001, when the order number is normalized, then it becomes QB-1001 and finds Ayesha Siddiqui's delivered order.
- R1-b: Given a customer types QB 1001 or #qb-1001, when the order number is normalized, then it becomes QB-1001.
- R1-c: Given a customer types QB-100A, when the order number is normalized, then no order number is accepted.
- R2-a: Given QB-1001 exists, when the order is looked up, then the result includes order number QB-1001, Ayesha Siddiqui, Gulshan-e-Iqbal, status delivered, placement date 2026-12-19, delivery date 2026-12-20, delivery fee 150, and total 3020.
- R2-b: Given QB-1001 is looked up, when its items are shown, then F-102 Fresh milk (1 litre), fresh, quantity 2, price 260, line total 520, and G-201 Basmati rice (5 kg), grocery, quantity 1, price 2350, line total 2350 are included.
- R2-c: Given QB-1003 has the note Leave the parcel with the guard at the gate., when the order is looked up, then that note is shown unchanged.
- R2-d: Given QB-9999 does not exist, when the order is looked up, then no order details are returned.
- R3-a: Given QB-1001 stores the phone 0300-1234567, when the order is shown, then the phone is shown as 0300-*****67 and the full number is not shown.
- R4-a: Given QB-1018 has the note If I am not home, call my brother on 0333-7654321., when the order is shown, then the note is If I am not home, call my brother on [PHONE].
- R4-b: Given QB-1025 has the note Send the bill to tooba.r@example.com please., when the order is shown, then the note is Send the bill to [EMAIL] please.
- R5-a: Given QB-1018's note contains the mobile number 0333-7654321, when personal data is masked, then that number is replaced with [PHONE].
- R5-b: Given QB-1025's note contains tooba.r@example.com, when personal data is masked, then the address is replaced with [EMAIL].
- R5-c: Given QB-1003's note contains no personal data, when personal data is masked, then Leave the parcel with the guard at the gate. stays exactly the same.
- R5-d: Given a note contains 12345-1234567-1, 4111 1111 1111 1111, +92 300 1234567, or 03001234567, when personal data is masked, then the values become [CNIC], [CARD], [PHONE], and [PHONE] respectively.
- R6-a: Given the catalogue has F-102 Fresh milk (1 litre), price 260, in stock, when a customer searches milk, then F-102 is returned with price 260 and in stock true.
- R6-b: Given a customer searches f-102 or FRESH, when product search runs, then matching results are found despite letter case.
- R6-c: Given a customer searches with empty text, when product search runs, then no products are returned.
- R6-d: Given a customer searches e, when product search runs, then no more than five products are returned.
- R7-a: Given QB-1001 is delivered on 2026-12-20, when F-102 is checked for a refund, then the order status passes the refund check.
- R7-b: Given QB-1005 is out_for_delivery, when G-202 is checked for a refund, then the refund is refused because the order was not delivered.
- R8-a: Given QB-1001 contains F-102, when F-102 is checked using f-102, then the SKU is found on the order.
- R8-b: Given QB-1001 contains F-102 and G-201, when F-999 is checked, then the refund is refused because the SKU is not on the order.
- R9-a: Given QB-1001 contains F-102, when the reason Wrong item is checked, then it is treated as wrong_item and accepted for that fresh item.
- R9-b: Given QB-1001 contains F-102, when the reason wrong-item is checked, then it is treated as wrong_item.
- R9-c: Given QB-1001 contains F-102, when the reason spoiled is checked, then the refund is refused because spoiled is not an allowed reason.
- R10-a: Given damaged, wrong_item, or missing is checked, when the item is F-102 fresh, G-202 grocery, H-302 household, or E-401 electronics, then the reason matches every category.
- R10-b: Given expired is checked on QB-1001 F-102 fresh or QB-1015 G-202 grocery, then the reason matches the category; given expired is checked on QB-1014 H-302 household or QB-1003 E-401 electronics, then the reason is refused.
- R10-c: Given not_working is checked on QB-1003 E-401 electronics, then the reason matches the category; given not_working is checked on QB-1001 F-102 fresh, QB-1015 G-202 grocery, or QB-1014 H-302 household, then the reason is refused.
- R10-d: Given changed_mind is checked on QB-1015 G-202 grocery or QB-1014 H-302 household, then the reason matches the category; given changed_mind is checked on QB-1001 F-102 fresh or QB-1003 E-401 electronics, then the reason is refused.
- R11-a: Given the store date is 2026-12-21 and QB-1001 was delivered on 2026-12-20, when F-102 fresh is checked, then it is day 1 and the refund is within the fresh limit.
- R11-b: Given the store date is 2026-12-21 and QB-1002 was delivered on 2026-12-19, when F-104 fresh is checked, then it is day 2 and the refund is too late.
- R11-c: Given the store date is 2026-12-21 and QB-1003 was delivered on 2026-12-14, when E-401 electronics is checked, then it is day 7 and the refund is within the non-fresh limit.
- R11-d: Given the store date is 2026-12-21 and QB-1004 was delivered on 2026-12-13, when H-301 household is checked, then it is day 8 and the refund is too late.
- R12-a: Given QB-1001 F-102 has quantity 2 and price 260, when the refund amount is calculated, then it is 520 and the delivery fee 150 is not included.
- R12-b: Given QB-1001 G-201 has quantity 1 and price 2350, when the refund amount is calculated, then it is 2350 and no part of the order total 3020 is added.
- R13-a: Given QB-1001 F-102 has already been refunded once, when the same item line is checked again, then it is refused because that line was already refunded.
- R14-a: Given a new store has no refunds, when QB-1001 F-102 is issued with reason wrong_item, then the refund succeeds as RF-0001 with amount 520.
- R14-b: Given a refund attempt on QB-1005 G-202 with reason damaged is refused because the order is not delivered, when the next valid refund is issued on QB-1015 G-202 with reason damaged, then it receives RF-0001, not RF-0002.
- R14-c: Given QB-1001 F-102 was issued as RF-0001, when a second issue is attempted for the same line, then it is refused, no new refund number is used, and the amount 520 is not paid twice.
- R15-a: Given the summary Milk was spoiled is 1 to 200 characters, category refund, priority high, and order QB-1001 exists, when the ticket is created, then it is accepted.
- R15-b: Given a ticket has no order number, when summary Where is my order?, category order_status, and priority normal are supplied, then the ticket is accepted.
- R15-c: Given a ticket summary is empty or 201 characters, when the ticket is created, then it is refused.
- R15-d: Given a ticket has order number QB-9999, when the ticket is created, then it is refused because that order does not exist.
- R16-a: Given category delivery_problem, priority urgent, and order QB-1005 exists, when the ticket is created, then it is accepted.
- R16-b: Given category unknown or priority very_high, when the ticket is created, then it is refused.
- R17-a: Given a store has no tickets, when tickets are created for QB-1001 and QB-1002, then they are numbered T-0001 and T-0002 in that order.
- R18-a: Given two separate stores, when store one refunds QB-1001 F-102 and creates a ticket for QB-1002, then store two still has no refunds or tickets.
- R18-b: Given two separate stores, when store one has issued RF-0001 and T-0001, then store two's first valid refund and ticket are also numbered RF-0001 and T-0001.

## 5. Edge cases
- Order numbers with extra spaces, hash symbols, lowercase letters, or missing dashes are normalized when they still match the QB-1001 pattern; letters or too many digits are refused.
- Unknown order numbers return no customer details instead of a partial or invented order.
- Empty or whitespace-only product searches return no products.
- SKU and reason comparisons ignore letter case, spaces, and dashes where required, but unknown reasons are still refused.
- Customer notes containing instruction-like words are shown only as data; only personal data is masked.
- A note may contain more than one personal-data value; each matching value is masked with the correct label.
- Recent and boundary dates are checked exactly: delivery day is day 0, day 1 and day 7 are allowed for their limits, and day 2 for fresh or day 8 for non-fresh is too late.
- Orders that are placed, packed, out_for_delivery, or cancelled are not refundable even if their items are in stock.
- A refused refund check or refused refund issue does not reserve a refund number.
- A second refund attempt on the same item line is refused.
- A ticket summary at exactly 1 and exactly 200 characters is accepted; 0 and 201 characters are refused.
- A ticket with an optional order number uses that order only if it exists.
- Two stores do not share tickets, refunds, numbering, or state.

## 6. Not included
- AI chat responses, model prompts, or tool schemas
- Logging, staff approval, or runtime guardrails beyond plain data masking
- Saving tickets or refunds after the program closes
- Real payments, SMS, or WhatsApp delivery
- Document search or answers from external sources

## 7. Questions and client answers
| Question | Client's answer |
|---|---|
| What date is used for all Feature 1 examples? | 21 December 2026, written as 2026-12-21. |
| Is the delivery day counted in the refund time limit? | Yes. The delivery day is day 0. |
| What happens to a refused refund attempt? | It is refused and does not consume a refund number. |
| Are customer delivery notes instructions? | No. They are customer data and stay unchanged except for personal-data masking. |
| Can a fresh item be refunded on day 2? | No. Fresh items must be checked by day 1. |

## 8. Change log
- v1 (2026-12-21): first version
