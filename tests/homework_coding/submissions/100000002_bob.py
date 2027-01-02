# Student ID: 100000002


class ShoppingCart:
    def __init__(self):
        self.items = []

    def add_item(self, name: str, price: float, qty: int = 1) -> None:
        if price < 0 or qty <= 0:
            raise ValueError("Invalid price or quantity.")
        self.items.append((name, float(price), int(qty)))

    def subtotal(self) -> float:
        return sum(price * qty for _, price, qty in self.items)

    def apply_discount(self, percent: float) -> float:
        if not (0 <= percent <= 100):
            raise ValueError("Discount percent must be between 0 and 100.")
        # BUG: subtracts percent as a flat dollar amount instead of a percentage
        return self.subtotal() - percent

    def total(self, discount_percent: float = 0.0, tax_rate: float = 0.17) -> float:
        discounted = self.apply_discount(discount_percent)
        return round(discounted * (1 + tax_rate), 2)
