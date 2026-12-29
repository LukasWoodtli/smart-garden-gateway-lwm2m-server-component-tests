<!--
SPDX-FileCopyrightText: GARDENA GmbH

SPDX-License-Identifier: GPL-3.0-or-later
-->

# Black box tests of the LwM2M Server

This directory contains black box tests for the LwM2M Server.
The test code is not allowed to use any code of the LwM2M Server.

It starts the LwM2M Server in a separate process and interacts with it using the LwM2M protocol and the BNW protocol
over domain sockets.

## IPSO definitions for the Rust server

With `--server rust`, the Rust server reads its IPSO object definitions from the
`ipso-registry` submodule of its checkout (`ipso-registry/definitions`). Run
`git submodule update --init` in the Rust server checkout first.
