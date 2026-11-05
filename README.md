<!--
SPDX-FileCopyrightText: GARDENA GmbH

SPDX-License-Identifier: GPL-3.0-or-later
-->

# Black box tests of the LwM2M Server

This directory contains black box tests for the LwM2M Server.
The test code is not allowed to use any code of the LwM2M Server.

It starts the LwM2M Server in a separate process and interacts with it using the LwM2M protocol and the BNW protocol
over domain sockets.
