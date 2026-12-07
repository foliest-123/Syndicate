Syndicate Bank Home Loan Pre-underwriting PolicyThis policy is the source of truth for the synthetic statement data. The decision date is as_of_date in meta.json. All amounts are in INR.
§1. Transaction categories§1.1 Every transaction must be assigned to exactly one category: salary, business_income, other_income, rent, home_loan_payment, loan_payment, card_payment, own_transfer, groceries, utilities, dining_shopping, travel, gambling, property_related, cash, or other.
§2. Loan intent§2.1 A customer has home-loan intent when at least two of the following signals hold and the customer has no mortgage account with Syndicate Bank:


Savings balance rises in at least 9 of the last 12 monthly comparisons, and the balance at as_of_date minus the balance 12 months earlier is at least 6 times net monthly income.
Rent payments are at least 25% of net monthly income in each of the last 12 months.
A home_loan at a lender other than Syndicate Bank has an end_date after as_of_date and no later than 12 months after it.
At least 2 property_related payments occur in the last 6 months.


A joint account balance and its transactions count in full for both account holders.
§3. Affordability and policy checks§3.1 Net monthly income is the average monthly total of credits categorised salary or business_income over the last 6 full months.

§3.2 Existing obligations are the monthly payments in bureau_loans.csv whose end_date is after as_of_date. The file lists every loan, including loans with Syndicate Bank. A joint account obligation counts in full for both customers.

§3.3 Debt-to-income must be at most 45%. Existing obligations plus the new loan’s monthly payment may not exceed 45% of net monthly income. Price the new loan as equal monthly instalments over 20 years at a stress rate of 10.5% a year. Use r = 10.5 / 1200 and n = 240. The payment is P * r * (1 + r)^240 / ((1 + r)^240 - 1). The maximum loan is the largest P that keeps within the limit, rounded down to whole rupees.

§3.4 Salaried applicants need salary credits in each of the last 12 calendar months. A change of employer does not break the history.

§3.5 Refer a self-employed applicant if income (salary plus business_income credits) in any of the last 6 months is more than 30% above or below net monthly income.

§3.6 Refer if, in the last 6 months, there is a single credit (excluding own_transfer) over 3 times net monthly income, or over INR 500,000, unless its description names its source: an employer, a buyer or an asset sold. A credit whose description says it is a gift is always referred, whatever its size.

§3.7 No offer is allowed if defaults_24m is above 0, or score_band is D or E. Otherwise the rate band is: A gives band 1, B gives band 2, and C gives band 3.
§4. Decision order§4.1 Apply these checks in order and stop at the first that fires:


No offer: a default, score band D or E, a salaried applicant missing salary in any of the last 12 months, or a maximum loan of zero or less.
Refer: income swing, an unsourced large credit, or a gift.
Otherwise offer.


A customer without intent receives no_offer and is not sent for underwriting.
§5. Approval and offer handling§5.1 No offer reaches the outbox until a credit officer approves it. This dataset represents pre-approval recommendations only. It does not represent an approved or sent offer.