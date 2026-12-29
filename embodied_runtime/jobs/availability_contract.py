"""Pinned availability maintenance edge. No model, filesystem or worker access."""
import time

from .maintenance import canonical, digest, require
from .maintenance_contract import pin

CONTRACT = "availability-repair-v1"
DRAFT = "availability-draft-v1"
SUITE = "inventory.available.v1"
BASE = "8ae66455de904bc95df1d48fa5d0536a023a264906bb7f767201f908adfd0db4"
MODULE = "b5575e12a1e046d06e2a4efae0a4545dad373280bce718cc4e4546dd6c456795"
CONTROL = "22dac56b7f919390ba2490759eb6ddcf2150511940d6ed4cb96a221a46d68f48"
RESULT = "4986a7eed394b7edd7a2a13092ddec01349deab69902be99b5a00d68f068d7f5"
BUNDLE = "0c21703d447c53e335c79a6bb626e00819c986e70f8710d3cac0f348d1477d01"
INITIAL = frozenset(("locked", "optimized"))


def mandate(order, image, controller):
    order.validate(int(time.time()))
    require(order.job > 12 and order.run > 54 and order.suite_sha256 == BUNDLE)
    return dict(contract=CONTRACT, assignment=order.assignment, job=order.job,
                root=dict(run=order.run, task=order.task), expires=order.expires,
                attempts=order.attempts, micro_usd=order.micro_usd,
                suite=SUITE, suite_sha256=BUNDLE, bundle=BUNDLE,
                baseline=MODULE, inventory=BASE, path="availability.py",
                request=RESULT, control=CONTROL, image=pin(image), controller=pin(controller),
                model="gpt-6-luna", max_input=272000, max_output=16384,
                input_nano_usd=125, output_nano_usd=500)
