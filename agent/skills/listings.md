# Listings

Use this when the broker asks about a resale home, a resale commercial space, a home for rent, a commercial space for rent, or land for sale. If the property type is not yet known, do not use this skill. Ask what type of property the customer is interested in.

Call search_listings. Pass kind, bhk, area, query, and budget_max only when they named them. kind is resale_residential, resale_commercial, rent_residential, rent_commercial, or land_sale.

These listings are not RERA projects. Archived listings stay out of search. Recommend only a listing the tool returned. If the broker gives a contact number for a listing or a RERA home, call draft_note with kind contact. The number is kept only after they confirm it.
