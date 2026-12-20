-- Removes the offer guards, offer lines, offers, the best-price look-up and spec prices.
DROP TRIGGER IF EXISTS offer_items_guard ON offer_items;
DROP TRIGGER IF EXISTS offers_guard ON offers;
DROP FUNCTION IF EXISTS offer_items_guard();
DROP FUNCTION IF EXISTS offers_guard();
DROP TABLE IF EXISTS offer_items;
DROP TABLE IF EXISTS offers;
DROP SEQUENCE IF EXISTS offer_no_seq;
DROP FUNCTION IF EXISTS best_spec_price(BIGINT, TEXT, TEXT, NUMERIC, NUMERIC, DATE);
DROP TABLE IF EXISTS spec_prices;
