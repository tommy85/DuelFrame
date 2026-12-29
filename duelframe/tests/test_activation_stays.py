"""The top cell restored for a payment need not be the activation source."""

import unittest

from duelframe.room.seat import PublicMove
from duelframe.shadow.base import GRAVE, OUT, DECK
from duelframe.shadow.ledger import aims


def slot(z,i,up=True):
    return (z<<1) | i<<6 | int(up)<<14


def trace(zone,top=1):
    target = PublicMove(["CardLockon",0,zone | top<<8,0,0])
    target.target_entry,target.prior_card = 12,88
    activation = PublicMove(["CardHappen",slot(zone,top),88,12<<16,88])
    activation.source_entry = 11
    exit_row = PublicMove(["CardMove",0,slot(zone,top),slot(DECK,0,False),88])
    exit_row.entry = 12
    return [target,activation,exit_row]


class ActivationStays(unittest.TestCase):
    def test_the_copy_used_as_material_and_the_activating_copy_are_distinct(self):
        for zone in (GRAVE,OUT):
            rows = trace(zone)
            final, departed = {},{}
            aimed = aims(rows,{(0,zone):[88]},(),{(0,zone,0):True},departures=departed,final_slots=final)
            self.assertEqual(departed,{0:12})
            self.assertEqual(final,{1:(0,zone,0)})
            self.assertEqual(aimed[0][0],aimed[1][0])
            self.assertIsNot(aimed[0],aimed[1])
            rows[1].source_entry = 12
            departed,final = {},{}
            aimed = aims(rows,{(0,zone):[88]},(),{(0,zone,0):True},departures=departed,final_slots=final)
            self.assertEqual(departed,{0:12,1:12})
            self.assertEqual(final,{})
            self.assertIs(aimed[0],aimed[1])

    def test_no_implicit_merge_with_a_closed_or_already_identified_copy(self):
        rows = trace(OUT)
        for face,entry in ((False,0),(True,14)):
            with self.assertRaises(ValueError):
                aims(rows,{(0,OUT):[88]},(),{(0,OUT,0):face},departures={},final_entries={(0,OUT,0):entry})
        with self.assertRaises(ValueError):
            aims(trace(GRAVE,2),{(0,GRAVE):[88,88]},(),departures={})
        with self.assertRaises(ValueError):
            aims(trace(GRAVE),{(0,GRAVE):[89]},(),departures={})

    def test_no_rebinding_of_an_unchanged_observed_final_object(self):
        activation = trace(GRAVE)[1]
        with self.assertRaises(ValueError):
            aims([activation],{(0,GRAVE):[88,88]},(),departures={},final_entries={(0,GRAVE,1):12})
        final = {}
        aims([activation],{(0,GRAVE):[88,88]},(),departures={},final_slots=final,
             final_entries={(0,GRAVE,0):11,(0,GRAVE,1):12})
        self.assertEqual(final,{0:(0,GRAVE,0)})

    def test_a_departure_in_another_slot_does_not_cover_the_announced_source(self):
        rows = trace(GRAVE,2)
        rows[2][2] = slot(GRAVE,1)
        with self.assertRaises(ValueError):
            aims(rows,{(0,GRAVE):[88,89]},(),departures={},final_slots={})

    def test_a_flip_ends_one_stay_without_inserting_a_different_object(self):
        turn = PublicMove(["CardFlipTurn",slot(OUT,1,False),0,0,0])
        turn.entry,turn.prior_card = 12,88
        with self.assertRaises(ValueError):
            aims([trace(OUT)[1],turn],{(0,OUT):[88,0]},(),
                 {(0,OUT,0):True,(0,OUT,1):False},departures={})
