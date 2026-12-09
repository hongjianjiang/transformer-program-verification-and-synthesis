import unittest

import torch

from uhat.model import Schedule, UhatConfig
from uhat.tasks import TASKS, enumerate_words
from uhat.train import probability_loss, train_once


class HardLossTests(unittest.TestCase):
    def test_forward_loss_unchanged_but_gradients_restored(self):
        values = torch.tensor([0., 1.], requires_grad=True)
        labels = torch.tensor([1., 0.])
        weights = torch.ones(2)
        old = probability_loss(values, labels, weights, hard=True, mode='legacy')
        old.backward()
        self.assertEqual(values.grad.abs().sum().item(), 0)
        values.grad.zero_()
        new = probability_loss(values, labels, weights, hard=True)
        self.assertEqual(old.item(), new.item())
        new.backward()
        self.assertTrue(torch.isfinite(values.grad).all())
        self.assertLess(values.grad[0].item(), 0)
        self.assertGreater(values.grad[1].item(), 0)

    def test_actual_hard_phase_updates_parameters(self):
        torch.set_num_threads(1)
        task = TASKS['ends_ab']
        # One term avoids a separately saturated OR of two constant-true terms.
        config = UhatConfig(task.alphabet, layers=1, heads_per_layer=1, terms=1)
        words = enumerate_words(task.alphabet, 3)
        models = {}
        for mode in ['legacy', 'straight_through']:
            schedule = Schedule(steps=4, hard_fraction=1, tau_start=1, tau_end=1, hard_loss=mode)
            models[mode] = train_once(task, config, schedule, words, 5, False).model
        torch.manual_seed(5)
        from uhat.model import BooleanUhat
        initial = BooleanUhat(config)
        self.assertTrue(all(torch.equal(a, b) for a, b in
                            zip(initial.parameters(), models['legacy'].parameters())))
        self.assertTrue(any(not torch.equal(a, b) for a, b in
                            zip(initial.parameters(), models['straight_through'].parameters())))

    def test_surrogate_hard_phase_gets_gradient_through_saturated_terms(self):
        # Two terms: the case the straight-through variant above avoids.
        torch.set_num_threads(1)
        task = TASKS['ends_ab']
        config = UhatConfig(task.alphabet, layers=1, heads_per_layer=1, terms=2)
        words = enumerate_words(task.alphabet, 3)
        schedule = Schedule(steps=4, hard_fraction=1, tau_start=1, tau_end=1,
                            hard_loss='surrogate')
        trained = train_once(task, config, schedule, words, 5, False).model
        torch.manual_seed(5)
        from uhat.model import BooleanUhat
        initial = BooleanUhat(config)
        self.assertTrue(any(not torch.equal(a, b) for a, b in
                            zip(initial.parameters(), trained.parameters())))

    def test_hard_phase_never_ends_below_its_starting_point(self):
        # Same seed => same soft phase, so every mode enters the hard phase with
        # the model 'legacy' freezes.  Keeping the best hard model means a
        # destructive hard phase (huge lr) cannot return anything worse.
        torch.set_num_threads(1)
        task = TASKS['ends_ab']
        config = UhatConfig(task.alphabet, layers=1, heads_per_layer=2, terms=2)
        words = enumerate_words(task.alphabet, 4)
        accuracy = {}
        for mode in ['legacy', 'straight_through', 'surrogate']:
            schedule = Schedule(steps=200, hard_fraction=0.5, hard_lr=5.0, hard_loss=mode)
            accuracy[mode] = train_once(task, config, schedule, words, 0, False).hard_accuracy
        self.assertGreaterEqual(accuracy['straight_through'], accuracy['legacy'])
        self.assertGreaterEqual(accuracy['surrogate'], accuracy['legacy'])


if __name__ == '__main__':
    unittest.main()
