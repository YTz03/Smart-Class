# Student Name: Carol Mizrahi


class ShoppingCart:
    def __init__(self):
        self.items = []

    def add_item(self, name: str, price: float, qty: int = 1) -> None:
        # BUG: missing validation for negative price / non-positive qty
        self.items.append((name, float(price), int(qty)))

    def subtotal(self) -> float:
        return sum(price * qty for _, price, qty in self.items)

    def apply_discount(self, percent: float) -> float:
        # Same BUG as Bob: flat subtraction instead of percentage
        return self.subtotal() - percent

    def total(self, discount_percent: float = 0.0, tax_rate: float = 0.17) -> float:
        discounted = self.apply_discount(discount_percent)
        return round(discounted * (1 + tax_rate), 2)
