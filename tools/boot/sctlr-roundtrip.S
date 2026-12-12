/* SPDX-License-Identifier: MIT */
/* Copyright (c) 2026 KontikiOS contributors */

	.text
	/* Probe v4's SCTLR write without leaving the identity-mapped page. */
	mrs	x10, CurrentEL
	cmp	x10, #4
	b.ne	.Lstop
	mrs	x9, sctlr_el1
	tbnz	x9, #0, .Lstop
	msr	sctlr_el1, x0
	isb
	mrs	x10, sctlr_el1
	tbz	x10, #0, .Lstop
	dsb	sy
	msr	sctlr_el1, x9
	isb
	mrs	x10, sctlr_el1
	tbz	x10, #0, .Lreset
.Lstop:
	wfi
	b	.Lstop
.Lreset:
	/* Append the unchanged pre-SCTLR reset block here. */
