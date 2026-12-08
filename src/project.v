/*
 * Copyright (c) 2026 Harkiret Singh
 * SPDX-License-Identifier: Apache-2.0
 *
 * Loom: a programmable protocol engine. Two state machines run timing-exact
 * programs on the pins; the board's microcontroller loads programs and moves
 * data through an SPI host port.
 *
 * Pins (engine pin numbers in brackets):
 *   ui_in[0] host SCK, ui_in[1] host CS_n, ui_in[2] host MOSI   [0-2, readable by programs too]
 *   ui_in[7:3]  general inputs                                    [3-7]
 *   uo_out[6:0] general outputs                                   [8-14]
 *   uo_out[7]   host MISO
 *   uio[7:0]    general bidirectional pins                        [16-23]
 */
`default_nettype none

module tt_um_harkiret01_loom (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    wire        we, re;
    wire [7:0]  addr;
    wire [31:0] wdata, rdata;
    wire [23:0] pin_out, pin_oe, level;
    wire [7:0]  irq;
    wire        miso;

    loom_hostspi host (
        .clk(clk), .rst_n(rst_n), .sck_in(ui_in[0]), .cs_n_in(ui_in[1]), .mosi_in(ui_in[2]), .miso(miso),
        .we(we), .re(re), .addr(addr), .wdata(wdata), .rdata(rdata));

    loom_core #(.N_SM(2)) core (
        .clk(clk), .rst_n(rst_n), .we(we), .re(re), .addr(addr), .wdata(wdata), .rdata(rdata),
        .pin_ext({uio_in, 8'hFF, ui_in}), .pin_out(pin_out), .pin_oe(pin_oe), .level(level), .irq(irq));

    assign uo_out  = {miso, pin_out[14:8]};
    assign uio_out = pin_out[23:16];
    assign uio_oe  = pin_oe[23:16];

    wire _unused = &{ena, level, irq, pin_out[15], pin_out[7:0], pin_oe[15:0], 1'b0};
endmodule
